
import json
import os
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from urllib.parse import urljoin


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

DELETE_WAIT_SECONDS = 120
DELETE_POLL_INTERVAL = 5

ALLOWED_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Configuration not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def api_request(
    url,
    token,
    method="GET",
    data=None,
    content_type="application/json"
):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json"
    }

    if data is not None:
        headers["Content-Type"] = content_type

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method
    )

    with urllib.request.urlopen(request, timeout=600) as response:
        response_data = response.read().decode(
            "utf-8", errors="replace"
        )

        if not response_data:
            return {}

        try:
            return json.loads(response_data)
        except json.JSONDecodeError:
            return {}


def validate_deployment_target(config):
    target_env = os.environ.get("TARGET_ENV", "").strip().upper()
    target_space_id = os.environ.get("TARGET_SPACE_ID", "").strip()

    if not target_env:
        raise RuntimeError(
            "TARGET_ENV is mandatory. "
            "Allowed values: SBX, DEV, UAT, PROD."
        )

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            f"Invalid TARGET_ENV: {target_env}. "
            "Allowed values: SBX, DEV, UAT, PROD."
        )

    if not target_space_id:
        raise RuntimeError(
            "TARGET_SPACE_ID is mandatory. Deployment stopped."
        )

    space_ids = config.get("space_ids")

    if not isinstance(space_ids, dict):
        raise RuntimeError(
            "Invalid pipeline configuration: space_ids is missing."
        )

    configured_space_id = space_ids.get(target_env)

    if not configured_space_id:
        raise RuntimeError(
            f"No Space ID configured for {target_env}. "
            "Deployment stopped."
        )

    if configured_space_id != target_space_id:
        raise RuntimeError(
            f"Target Space ID does not match {target_env}. "
            "Deployment stopped for safety."
        )

    return target_env, target_space_id


def get_qvf_file():
    qvf_path = os.environ.get("QVF_PATH")

    if qvf_path:
        path = Path(qvf_path)

        if not path.is_absolute():
            path = ROOT / path
    else:
        directory = Path(
            os.environ.get("QVF_DIRECTORY", "dist")
        )

        if not directory.is_absolute():
            directory = ROOT / directory

        qvf_files = list(directory.glob("*.qvf"))

        if not qvf_files:
            raise FileNotFoundError(
                f"No QVF artifact found in {directory}"
            )

        path = max(
            qvf_files,
            key=lambda item: item.stat().st_mtime
        )

    if not path.is_file():
        raise FileNotFoundError(
            f"QVF file not found: {path}"
        )

    if path.suffix.lower() != ".qvf":
        raise ValueError(
            "Invalid artifact. Expected .qvf file."
        )

    if path.stat().st_size == 0:
        raise ValueError("QVF artifact is empty.")

    return path


def get_item_details(item):
    attributes = item.get("resourceAttributes") or {}

    app_id = (
        item.get("resourceId")
        or attributes.get("id")
        or item.get("id")
    )

    app_name = (
        item.get("name")
        or attributes.get("name")
    )

    space_id = (
        item.get("spaceId")
        or attributes.get("spaceId")
    )

    resource_type = (
        item.get("resourceType")
        or attributes.get("resourceType")
    )

    return {
        "id": app_id,
        "name": app_name,
        "space_id": space_id,
        "resource_type": resource_type
    }


def get_existing_apps(tenant, token, space_id, app_name):
    print("\nChecking existing application in target Space...")

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100
    })

    next_url = f"{tenant}/api/v1/items?{params}"

    matching_apps = []
    visited_urls = set()

    while next_url:
        if next_url in visited_urls:
            raise RuntimeError(
                "Repeated pagination URL detected."
            )

        visited_urls.add(next_url)

        result = api_request(next_url, token)

        items = result.get("data", [])

        if not isinstance(items, list):
            raise RuntimeError(
                "Unexpected Qlik Items API response."
            )

        for item in items:
            details = get_item_details(item)

            if details["name"] != app_name:
                continue

            if (
                details["resource_type"]
                and details["resource_type"].lower() != "app"
            ):
                continue

            if not details["space_id"]:
                raise RuntimeError(
                    "An application with the requested name "
                    "was found, but its Space ID could not be verified. "
                    "Deployment stopped for safety."
                )

            if details["space_id"] != space_id:
                continue

            if not details["id"]:
                raise RuntimeError(
                    "Existing application ID could not be verified. "
                    "Deployment stopped for safety."
                )

            matching_apps.append({
                "id": details["id"],
                "name": details["name"],
                "space_id": details["space_id"]
            })

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        if not next_link:
            next_link = result.get("next")

        if next_link:
            next_url = urljoin(
                f"{tenant}/",
                next_link
            )
        else:
            next_url = None

    print(
        f"Matching applications in selected Space: "
        f"{len(matching_apps)}"
    )

    return matching_apps


def wait_for_app_deletion(
    tenant,
    token,
    space_id,
    app_name
):
    print("\nVerifying application deletion...")

    start_time = time.time()

    while time.time() - start_time < DELETE_WAIT_SECONDS:
        remaining_apps = get_existing_apps(
            tenant,
            token,
            space_id,
            app_name
        )

        if not remaining_apps:
            print("Deletion verified successfully.")
            return

        print(
            "Application still exists. "
            f"Retrying in {DELETE_POLL_INTERVAL} seconds..."
        )

        time.sleep(DELETE_POLL_INTERVAL)

    raise RuntimeError(
        "Application deletion could not be verified. "
        "Import cancelled."
    )


def delete_existing_app(
    tenant,
    token,
    app_id,
    space_id,
    app_name
):
    print("\nExisting application detected.")
    print(f"Existing App ID: {app_id}")
    print(f"Verified Target Space ID: {space_id}")

    print("Deleting existing application...")

    delete_url = f"{tenant}/api/v1/apps/{app_id}"

    api_request(
        delete_url,
        token,
        method="DELETE"
    )

    print("Delete request completed.")

    wait_for_app_deletion(
        tenant,
        token,
        space_id,
        app_name
    )


def import_qvf(
    tenant,
    token,
    qvf_file,
    space_id,
    app_name
):
    print("\nImporting QVF artifact...")

    params = urllib.parse.urlencode({
        "spaceId": space_id,
        "name": app_name,
        "mode": "NEW"
    })

    import_url = (
        f"{tenant}/api/v1/apps/import?{params}"
    )

    with open(qvf_file, "rb") as file:
        qvf_data = file.read()

    if not qvf_data:
        raise RuntimeError("QVF artifact is empty.")

    result = api_request(
        import_url,
        token,
        method="POST",
        data=qvf_data,
        content_type="application/octet-stream"
    )

    attributes = result.get("attributes", {})

    deployed_app_id = (
        attributes.get("id")
        or result.get("id")
    )

    if not deployed_app_id:
        raise RuntimeError(
            "Qlik did not return the imported App ID."
        )

    deployed_app_name = (
        attributes.get("name")
        or result.get("name")
        or app_name
    )

    return deployed_app_id, deployed_app_name


def write_github_output(
    app_id,
    target_space_id,
    target_env
):
    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    with open(
        github_output,
        "a",
        encoding="utf-8"
    ) as file:
        file.write(f"app_id={app_id}\n")
        file.write(f"target_space_id={target_space_id}\n")
        file.write(f"environment={target_env}\n")


def deploy_qvf():
    config = load_config()

    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")

    if not tenant or not token:
        raise RuntimeError(
            "Qlik tenant URL or API Key is missing."
        )

    # Mandatory environment and Space ID validation.
    target_env, target_space_id = validate_deployment_target(
        config
    )

    app_name = os.environ.get("APP_NAME")

    if not app_name:
        app_name = config["project"]["base_app"]

    app_name = app_name.strip()

    if not app_name:
        raise ValueError(
            "Application name cannot be empty."
        )

    qvf_file = get_qvf_file()

    print("=" * 55)
    print("Starting Qlik QVF Deployment")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Target Environment: {target_env}")
    print(f"Target Space ID: {target_space_id}")
    print(f"QVF Artifact: {qvf_file.name}")
    print(f"Artifact Size: {qvf_file.stat().st_size} bytes")

    # STEP 1: Find existing app in selected target Space.
    existing_apps = get_existing_apps(
        tenant,
        token,
        target_space_id,
        app_name
    )

    if len(existing_apps) > 1:
        raise RuntimeError(
            f"Multiple applications named '{app_name}' "
            "found in the selected target Space. "
            "Deployment stopped. No application was deleted."
        )

    # STEP 2: Delete existing app, if found.
    if existing_apps:
        existing_app = existing_apps[0]

        delete_existing_app(
            tenant,
            token,
            existing_app["id"],
            target_space_id,
            app_name
        )
    else:
        print(
            "\nNo existing application found. "
            "A new application will be created."
        )

    # STEP 3: Import the new QVF artifact.
    deployed_app_id, deployed_app_name = import_qvf(
        tenant,
        token,
        qvf_file,
        target_space_id,
        app_name
    )

    # STEP 4: Save GitHub Actions outputs.
    write_github_output(
        deployed_app_id,
        target_space_id,
        target_env
    )

    # STEP 5: Deployment summary.
    print("\n" + "=" * 55)
    print("DEPLOYMENT SUCCESSFUL")
    print("=" * 55)

    print(f"Application: {deployed_app_name}")
    print(f"New Application ID: {deployed_app_id}")
    print(f"Target Space ID: {target_space_id}")
    print(f"Artifact: {qvf_file.name}")

    print("\nQVF replacement completed successfully.")


if __name__ == "__main__":
    try:
        deploy_qvf()

    except urllib.error.HTTPError as error:
        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print(f"HTTP Status: {error.code}")
        print(f"Qlik API Error: {error_body}")

        sys.exit(1)

    except Exception as error:
        print(f"\nERROR: {error}")
        sys.exit(1)
