import json
import os
import sys
import time
import uuid
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "")

APP_NAME = os.getenv("APP_NAME", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()
TARGET_ENV = os.environ.get("TARGET_ENV", "").strip().upper()

ALLOWED_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, "r", encoding="utf-8") as file:
        return json.load(file)


def validate_environment():
    target_env = os.environ.get("TARGET_ENV", "").strip().upper()
    target_space_id = os.environ.get("TARGET_SPACE_ID", "").strip()

    if not target_env:
        raise ValueError("TARGET_ENV is required.")

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise ValueError(
            f"Invalid TARGET_ENV: {target_env}. "
            "Allowed values: SBX, DEV, UAT, PROD."
        )

    if not target_space_id:
        raise ValueError("TARGET_SPACE_ID is required.")

    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "APP_NAME": APP_NAME,
        "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
    }

    missing = [
        key for key, value in required.items()
        if not value
    ]

    if missing:
        raise ValueError(
            "Missing environment variables: "
            + ", ".join(missing)
        )


def validate_deployment_target(config):
    space_ids = config.get("space_ids", {})

    if not isinstance(space_ids, dict):
        raise ValueError(
            "Invalid configuration: space_ids must be an object"
        )

    target_env = os.environ.get("TARGET_ENV", "").strip().upper()
    target_space_id = os.environ.get("TARGET_SPACE_ID", "").strip()

    if not target_env:
        raise ValueError("TARGET_ENV is required.")

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise ValueError(f"Invalid TARGET_ENV: {target_env}")

    if not target_space_id:
        raise ValueError("TARGET_SPACE_ID is required.")

    configured_space_id = space_ids.get(target_env)

    if not configured_space_id:
        raise ValueError(
            f"{target_env} Space ID is missing in pipeline_config.json"
        )

    if configured_space_id != target_space_id:
        raise ValueError(
            f"TARGET_SPACE_ID does not match configured {target_env} Space ID"
        )

    if target_env in {"UAT", "PROD"}:
        dev_space_id = space_ids.get("DEV")

        if not dev_space_id:
            raise ValueError(
                "DEV Space ID is missing in pipeline_config.json"
            )

        if SOURCE_SPACE_ID != dev_space_id:
            raise ValueError(
                "Managed Space deployment must use DEV Shared Space "
                "as the source."
            )

        if target_space_id == dev_space_id:
            raise ValueError(
                "Managed target cannot be the DEV source space."
            )

    elif target_env == "DEV":
        sbx_space_id = space_ids.get("SBX")

        if sbx_space_id and SOURCE_SPACE_ID:
            if SOURCE_SPACE_ID != sbx_space_id:
                raise ValueError(
                    "DEV deployment source must be the configured SBX Space."
                )

    elif target_env == "SBX":
        if SOURCE_SPACE_ID == target_space_id:
            raise ValueError(
                "Source and target spaces cannot be the same."
            )

    print(f"Target Environment : {target_env}")
    print(f"Target Space ID    : {target_space_id}")


# ---------------------------------------------------------
# API HELPERS
# ---------------------------------------------------------

def api_request(
    endpoint,
    method="GET",
    body=None,
    content_type="application/json",
    timeout=180
):
    url = f"{TENANT_URL}{endpoint}"

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    if content_type:
        headers["Content-Type"] = content_type

    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=timeout
        ) as response:

            response_data = response.read()

            if not response_data:
                return {}

            try:
                return json.loads(
                    response_data.decode("utf-8")
                )
            except json.JSONDecodeError:
                return response_data

    except urllib.error.HTTPError as error:
        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise RuntimeError(
            f"Qlik API Error: HTTP {error.code}\n"
            f"Endpoint: {endpoint}\n"
            f"Response: {error_body}"
        ) from error

    except urllib.error.URLError as error:
        raise RuntimeError(
            f"Qlik API connection failed: {error}"
        ) from error


def get_item_name(item):
    attributes = item.get("resourceAttributes", {})

    return (
        attributes.get("name")
        or item.get("name")
        or item.get("attributes", {}).get("name")
    )


def get_item_id(item):
    attributes = item.get("resourceAttributes", {})

    return (
        attributes.get("id")
        or item.get("id")
        or item.get("resourceId")
    )


def get_existing_apps(space_id):
    query = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100
    })

    response = api_request(
        f"/api/v1/items?{query}"
    )

    items = response.get("data", [])

    if not isinstance(items, list):
        raise RuntimeError(
            "Unexpected response while retrieving Qlik apps."
        )

    return items


def find_app_by_name(space_id, app_name):
    existing_apps = get_existing_apps(space_id)

    matches = [
        app for app in existing_apps
        if get_item_name(app) == app_name
    ]

    if len(existing_apps) > 1:
        if len(matches) > 1:
            raise RuntimeError(
                f"Multiple apps named '{app_name}' found "
                f"in Space {space_id}. Deployment stopped for safety."
            )

    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple apps named '{app_name}' found "
            f"in Space {space_id}. Deployment stopped for safety."
        )

    return matches[0] if matches else None


# ---------------------------------------------------------
# QVF FILE
# ---------------------------------------------------------

def get_qvf_file():
    configured_path = os.getenv("QVF_FILE_PATH", "").strip()

    if configured_path:
        path = Path(configured_path)

        if not path.is_absolute():
            path = ROOT / path

        if not path.exists() or path.suffix.lower() != ".qvf":
            raise FileNotFoundError(
                f"Configured QVF file not found: {path}"
            )

        return path

    configured_dir = os.getenv("QVF_DIR", "").strip()

    search_root = (
        Path(configured_dir)
        if configured_dir
        else ROOT
    )

    if not search_root.is_absolute():
        search_root = ROOT / search_root

    if not search_root.exists():
        raise FileNotFoundError(
            f"QVF search directory not found: {search_root}"
        )

    qvf_files = list(search_root.rglob("*.qvf"))

    if not qvf_files:
        raise FileNotFoundError(
            f"No QVF file found in: {search_root}"
        )

    exact_matches = [
        path for path in qvf_files
        if path.stem.lower() == APP_NAME.lower()
    ]

    if len(exact_matches) == 1:
        return exact_matches[0]

    if len(qvf_files) == 1:
        return qvf_files[0]

    raise RuntimeError(
        "Multiple QVF files found. Set QVF_FILE_PATH "
        "to the exact artifact file."
    )


# ---------------------------------------------------------
# DELETE APP - SHARED SPACES ONLY
# SBX / DEV EXISTING LOGIC PRESERVED
# ---------------------------------------------------------

def wait_for_app_deletion(
    space_id,
    app_name,
    attempts=30,
    delay_seconds=2
):
    for attempt in range(attempts):
        time.sleep(delay_seconds)

        existing_app = find_app_by_name(
            space_id,
            app_name
        )

        if not existing_app:
            print("Existing Shared app deleted successfully.")
            return True

    raise RuntimeError(
        "Existing Shared app could not be deleted within timeout."
    )


def delete_existing_app(space_id, app_name):
    existing_app = find_app_by_name(
        space_id,
        app_name
    )

    if not existing_app:
        print(
            f"No existing app named '{app_name}' "
            "found in Shared Space."
        )
        return

    app_id = get_item_id(existing_app)

    if not app_id:
        raise RuntimeError(
            "Could not identify existing Shared Space app ID."
        )

    print(
        f"Existing Shared app found. Deleting: {app_id}"
    )

    api_request(
        f"/api/v1/apps/{urllib.parse.quote(app_id, safe='')}",
        method="DELETE"
    )

    wait_for_app_deletion(
        space_id,
        app_name
    )


# Backward-compatible function name.
def delete_existing_shared_app(space_id, app_name):
    return delete_existing_app(space_id, app_name)


# ---------------------------------------------------------
# DELETE TEMPORARY STAGING APP ONLY
# ---------------------------------------------------------

def delete_staging_app(staging_app_id, staging_name):

    if not staging_app_id:
        raise RuntimeError(
            "Staging App ID is missing. Cannot clean up safely."
        )

    if not staging_name.startswith("__CICD_STAGE__"):
        raise RuntimeError(
            "Safety check failed. This is not a staging app."
        )

    print(
        f"Deleting temporary staging app: {staging_name}"
    )

    print(
        f"Staging App ID: {staging_app_id}"
    )

    api_request(
        f"/api/v1/apps/{urllib.parse.quote(staging_app_id, safe='')}",
        method="DELETE"
    )

    for attempt in range(30):
        time.sleep(2)

        try:
            api_request(
                f"/api/v1/apps/{urllib.parse.quote(staging_app_id, safe='')}"
            )

        except RuntimeError as error:
            if "HTTP 404" in str(error):
                print(
                    "Temporary staging app deleted successfully."
                )
                return

            raise

    raise RuntimeError(
        "Temporary staging app could not be deleted within timeout."
    )


# ---------------------------------------------------------
# IMPORT QVF INTO SHARED SPACE
# ---------------------------------------------------------

def import_qvf(qvf_path, space_id, import_name):

    print(f"Importing QVF: {qvf_path}")
    print(f"Import Space : {space_id}")
    print(f"Import Name  : {import_name}")

    query = urllib.parse.urlencode({
        "spaceId": space_id,
        "name": import_name,
        "mode": "NEW"
    })

    with open(qvf_path, "rb") as file:
        qvf_data = file.read()

    if not qvf_data:
        raise RuntimeError("QVF file is empty.")

    response = api_request(
        f"/api/v1/apps/import?{query}",
        method="POST",
        body=qvf_data,
        content_type="application/octet-stream",
        timeout=600
    )

    app_id = (
        response.get("attributes", {}).get("id")
        or response.get("id")
    )

    if not app_id:
        raise RuntimeError(
            "QVF import response did not contain an app ID:\n"
            + json.dumps(response, indent=2)
        )

    print(
        f"QVF imported successfully. App ID: {app_id}"
    )

    return app_id


# ---------------------------------------------------------
# MANAGED SPACE - PUBLISH / REPUBLISH
# ---------------------------------------------------------

def publish_to_managed_space(
    source_app_id,
    target_space_id,
    app_name
):

    existing_app = find_app_by_name(
        target_space_id,
        app_name
    )

    endpoint = (
        f"/api/v1/apps/"
        f"{urllib.parse.quote(source_app_id, safe='')}"
        f"/publish"
    )

    if existing_app:

        target_app_id = get_item_id(existing_app)

        if not target_app_id:
            raise RuntimeError(
                "Could not identify existing Managed Space app ID."
            )

        print(
            f"Existing Managed app found: {target_app_id}"
        )

        print(
            "Republishing existing Managed app..."
        )

        response = api_request(
            endpoint,
            method="PUT",
            body={
                "targetId": target_app_id,
                "checkOriginAppId": False,
                "data": "target",
                "attributes": {
                    "name": app_name,
                    "description": ""
                }
            }
        )

        published_app_id = (
            response.get("attributes", {}).get("id")
            or response.get("id")
            or target_app_id
        )

        print(
            f"Managed app republished successfully: "
            f"{published_app_id}"
        )

    else:

        print(
            "No existing Managed app found."
        )

        print(
            "Publishing new app..."
        )

        response = api_request(
            endpoint,
            method="POST",
            body={
                "spaceId": target_space_id,
                "data": "source",
                "attributes": {
                    "name": app_name,
                    "description": ""
                }
            }
        )

        published_app_id = (
            response.get("attributes", {}).get("id")
            or response.get("id")
        )

        if not published_app_id:
            raise RuntimeError(
                "Publish response did not contain an app ID:\n"
                + json.dumps(response, indent=2)
            )

        print(
            f"Managed app published successfully: "
            f"{published_app_id}"
        )

    return published_app_id


# ---------------------------------------------------------
# GITHUB ACTIONS OUTPUT
# ---------------------------------------------------------

def write_github_output(name, value):

    output_file = os.getenv("GITHUB_OUTPUT")

    if not output_file:
        return

    with open(
        output_file,
        "a",
        encoding="utf-8"
    ) as file:

        file.write(f"{name}={value}\n")


# ---------------------------------------------------------
# DEPLOYMENT
# ---------------------------------------------------------

def deploy_qvf():

    validate_environment()

    config = load_config()

    validate_deployment_target(config)

    qvf_path = get_qvf_file()

    print("\n========== QLIK DEPLOYMENT ==========")

    print(f"App Name   : {APP_NAME}")
    print(f"Target Env : {TARGET_ENV}")
    print(f"QVF File   : {qvf_path}")

    print("=====================================\n")

    # -----------------------------------------------------
    # SBX / DEV: IMPORT INTO SHARED SPACE
    # -----------------------------------------------------

    if TARGET_ENV in {"SBX", "DEV"}:

        print(
            f"Starting {TARGET_ENV} Shared Space deployment."
        )

        delete_existing_app(
            TARGET_SPACE_ID,
            APP_NAME
        )

        imported_app_id = import_qvf(
            qvf_path,
            TARGET_SPACE_ID,
            APP_NAME
        )

        write_github_output(
            "app_id",
            imported_app_id
        )

        write_github_output(
            "deployed_app_id",
            imported_app_id
        )

        print(
            "\nShared Space deployment completed."
        )

    # -----------------------------------------------------
    # UAT / PROD: TEMPORARY STAGING + PUBLISH
    # ORIGINAL SOURCE APP WILL NOT BE DELETED
    # -----------------------------------------------------

    elif TARGET_ENV in {"UAT", "PROD"}:

        run_id = (
            os.getenv("GITHUB_RUN_ID")
            or uuid.uuid4().hex[:12]
        )

        safe_app_name = "".join(
            character
            if character.isalnum() or character in "-_"
            else "_"
            for character in APP_NAME
        )

        staging_name = (
            f"__CICD_STAGE__{safe_app_name}__{run_id}"
        )

        print(
            f"\nStarting {TARGET_ENV} Managed Space deployment."
        )

        print(
            "Original DEV source app will remain unchanged."
        )

        print(
            "Creating temporary staging app in DEV Shared Space."
        )

        # STEP 1: IMPORT TEMPORARY STAGING APP

        staging_app_id = import_qvf(
            qvf_path,
            SOURCE_SPACE_ID,
            staging_name
        )

        # STEP 2: PUBLISH TO UAT / PROD

        print(
            f"\nPublishing application to {TARGET_ENV}."
        )

        published_app_id = publish_to_managed_space(
            staging_app_id,
            TARGET_SPACE_ID,
            APP_NAME
        )

        # STEP 3: DELETE ONLY TEMPORARY STAGING APP
        # Runs only after successful publishing.

        print(
            "\nPublish successful. Cleaning temporary staging app."
        )

        delete_staging_app(
            staging_app_id,
            staging_name
        )

        # STEP 4: GITHUB OUTPUT

        write_github_output(
            "staging_app_id",
            staging_app_id
        )

        write_github_output(
            "published_app_id",
            published_app_id
        )

        write_github_output(
            "deployed_app_id",
            published_app_id
        )

        print(
            f"\n{TARGET_ENV} Managed Space deployment completed."
        )

    print(
        "\n========== DEPLOYMENT SUCCESS =========="
    )


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

if __name__ == "__main__":

    try:
        deploy_qvf()

    except Exception as error:
        print("\nDEPLOYMENT FAILED")
        print(str(error))
        sys.exit(1)
