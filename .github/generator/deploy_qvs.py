
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error


# =========================================================
# CONFIGURATION
# =========================================================

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "")

SCRIPT_ID = (
    os.getenv("APP_ID", "").strip()
    or os.getenv("SCRIPT_ID", "").strip()
    or os.getenv("SOURCE_APP_ID", "").strip()
)

APP_NAME = os.getenv("APP_NAME", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()
TARGET_ENV = os.getenv("TARGET_ENV", "").strip().upper()

SCRIPT_USAGE = "DATA_PREPARATION"

SPACE_IDS = {
    "SBX": "6b07e76a3cb3d1a70bf4f769",
    "DEV": "6b07e72749b620f2cf60c3fd",
    "UAT": "6b07e77c3cb3d1a70bf4f770",
    "PROD": "6b07e78f6a136a0488dd9408",
}

MAX_PAGES = 100
REQUEST_TIMEOUT = 60


# =========================================================
# VALIDATION
# =========================================================

def validate_environment():

    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "APP_ID": SCRIPT_ID,
        "APP_NAME": APP_NAME,
        "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
        "TARGET_SPACE_ID": TARGET_SPACE_ID,
        "TARGET_ENV": TARGET_ENV,
    }

    missing = [
        key for key, value in required.items()
        if not value
    ]

    if missing:
        raise RuntimeError(
            "Missing environment variables: "
            + ", ".join(missing)
        )

    if TARGET_ENV not in SPACE_IDS:
        raise RuntimeError(
            f"Invalid TARGET_ENV: {TARGET_ENV}"
        )

    if SPACE_IDS[TARGET_ENV] != TARGET_SPACE_ID:
        raise RuntimeError(
            "TARGET_ENV does not match TARGET_SPACE_ID."
        )

    if SOURCE_SPACE_ID == TARGET_SPACE_ID:
        raise RuntimeError(
            "Source and target spaces cannot be the same."
        )

    if SOURCE_SPACE_ID not in (
        SPACE_IDS["SBX"],
        SPACE_IDS["DEV"]
    ):
        raise RuntimeError(
            "Source must be SBX or DEV."
        )

    expected_sources = {
        "SBX": SPACE_IDS["DEV"],
        "DEV": SPACE_IDS["SBX"],
        "UAT": SPACE_IDS["DEV"],
        "PROD": SPACE_IDS["DEV"],
    }

    if SOURCE_SPACE_ID != expected_sources[TARGET_ENV]:
        raise RuntimeError(
            f"{TARGET_ENV} deployment must use its configured "
            "source space."
        )

    print("Environment validation successful.")
    print(f"Deployment Type: QVS")
    print(f"Script Name: {APP_NAME}")
    print(f"Script ID: {SCRIPT_ID}")
    print(f"Source Space: {SOURCE_SPACE_ID}")
    print(f"Target Environment: {TARGET_ENV}")
    print(f"Target Space: {TARGET_SPACE_ID}")


# =========================================================
# API REQUEST
# =========================================================

def api_request(
    method,
    endpoint,
    payload=None,
    expected_status=None
):

    url = TENANT_URL + endpoint

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    data = None

    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url=url,
        data=data,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=REQUEST_TIMEOUT
        ) as response:

            status = response.status
            response_body = response.read().decode(
                "utf-8",
                errors="replace"
            )

            if expected_status and status not in expected_status:
                raise RuntimeError(
                    f"Unexpected HTTP status: {status}"
                )

            if not response_body:
                return {}

            try:
                return json.loads(response_body)
            except json.JSONDecodeError:
                return {"response": response_body}

    except urllib.error.HTTPError as error:

        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise RuntimeError(
            f"Qlik API Error: {method} {endpoint}\n"
            f"HTTP Status: {error.code}\n"
            f"Response: {error_body}"
        ) from error

    except urllib.error.URLError as error:

        raise RuntimeError(
            f"Qlik API connection failed: {error}"
        ) from error


# =========================================================
# APP DETAILS
# =========================================================

def get_script_details(script_id):

    print("Fetching source Script details...")

    response = api_request(
        "GET",
        f"/api/v1/apps/{urllib.parse.quote(script_id, safe='')}"
    )

    attributes = response.get("attributes", response)

    return attributes


def validate_source_script():

    details = get_script_details(SCRIPT_ID)

    actual_id = details.get("id", SCRIPT_ID)
    actual_name = details.get("name", "")
    actual_usage = details.get("usage", "")
    actual_space = details.get("spaceId", "")

    if actual_id != SCRIPT_ID:
        raise RuntimeError(
            "Source Script ID verification failed."
        )

    if actual_usage != SCRIPT_USAGE:
        raise RuntimeError(
            f"Selected object is not a QVS Script. "
            f"Expected usage={SCRIPT_USAGE}, "
            f"received usage={actual_usage}."
        )

    if actual_space and actual_space != SOURCE_SPACE_ID:
        raise RuntimeError(
            "Source Script does not belong to the selected "
            "source space."
        )

    if actual_name and actual_name != APP_NAME:
        raise RuntimeError(
            f"Script name mismatch. "
            f"Selected={APP_NAME}, Qlik={actual_name}"
        )

    print("Source Script verified successfully.")

    return details


# =========================================================
# FIND EXISTING SCRIPTS
# =========================================================

def get_existing_scripts(space_id):

    print(
        f"Searching existing Scripts in {TARGET_ENV}..."
    )

    scripts = []
    next_url = (
        "/api/v1/items?"
        + urllib.parse.urlencode({
            "resourceType": "app",
            "spaceId": space_id,
            "limit": 100,
        })
    )

    page_count = 0

    while next_url and page_count < MAX_PAGES:

        if next_url.startswith("http"):
            parsed = urllib.parse.urlparse(next_url)
            next_url = parsed.path + (
                "?" + parsed.query if parsed.query else ""
            )

        response = api_request("GET", next_url)

        items = response.get("data", [])

        for item in items:

            usage = item.get("usage", "")

            if usage != SCRIPT_USAGE:
                continue

            if item.get("resourceType") != "app":
                continue

            scripts.append(item)

        links = response.get("links", {})
        next_link = links.get("next")

        if isinstance(next_link, dict):
            next_url = next_link.get("href")
        else:
            next_url = next_link

        page_count += 1

    if page_count >= MAX_PAGES and next_url:
        raise RuntimeError(
            "Maximum pagination limit reached while "
            "searching target Scripts."
        )

    print(f"Existing Scripts found: {len(scripts)}")

    return scripts


def find_same_name_script(scripts):

    matches = [
        item for item in scripts
        if item.get("name", "").strip().casefold()
        == APP_NAME.casefold()
    ]

    if len(matches) > 1:
        raise RuntimeError(
            "Multiple same-name Scripts found in target space. "
            "Deployment stopped to avoid deleting the wrong object."
        )

    return matches[0] if matches else None


# =========================================================
# SHARED SPACE DEPLOYMENT
# SBX / DEV
# =========================================================

def deploy_to_shared_space():

    print("\nStarting Shared Space deployment...")

    existing_scripts = get_existing_scripts(
        TARGET_SPACE_ID
    )

    existing = find_same_name_script(
        existing_scripts
    )

    if existing:

        existing_id = (
            existing.get("resourceId")
            or existing.get("id")
        )

        if not existing_id:
            raise RuntimeError(
                "Existing target Script ID not found."
            )

        if existing_id == SCRIPT_ID:
            raise RuntimeError(
                "Source and target Script IDs are identical. "
                "Source will not be deleted."
            )

        print(
            f"Existing target Script found: {APP_NAME}"
        )

        print(
            f"Deleting old target Script: {existing_id}"
        )

        api_request(
            "DELETE",
            f"/api/v1/apps/{urllib.parse.quote(existing_id, safe='')}"
        )

        print("Old target Script deleted.")

    print("Copying source Script to target Shared Space...")

    copy_payload = {
        "attributes": {
            "name": APP_NAME,
            "usage": SCRIPT_USAGE,
            "spaceId": TARGET_SPACE_ID,
        }
    }

    response = api_request(
        "POST",
        f"/api/v1/apps/{urllib.parse.quote(SCRIPT_ID, safe='')}/copy",
        copy_payload
    )

    attributes = response.get("attributes", response)

    copied_id = attributes.get("id")

    if not copied_id:
        raise RuntimeError(
            "Qlik copy API did not return the copied Script ID."
        )

    copied_details = get_script_details(copied_id)

    copied_attributes = copied_details

    if copied_attributes.get("usage") != SCRIPT_USAGE:
        raise RuntimeError(
            "Copied object usage verification failed."
        )

    if copied_attributes.get("name") != APP_NAME:
        raise RuntimeError(
            "Copied Script name verification failed."
        )

    if (
        copied_attributes.get("spaceId")
        and copied_attributes.get("spaceId") != TARGET_SPACE_ID
    ):
        raise RuntimeError(
            "Copied Script is not in the requested target space."
        )

    print("\nShared Space deployment successful.")
    print(f"Target Script ID: {copied_id}")


# =========================================================
# MANAGED SPACE DEPLOYMENT
# UAT / PROD
# =========================================================

def deploy_to_managed_space():

    print("\nStarting Managed Space deployment...")

    existing_scripts = get_existing_scripts(
        TARGET_SPACE_ID
    )

    existing = find_same_name_script(
        existing_scripts
    )

    if existing:

        target_id = (
            existing.get("resourceId")
            or existing.get("id")
        )

        if not target_id:
            raise RuntimeError(
                "Existing Managed Space Script ID not found."
            )

        if target_id == SCRIPT_ID:
            raise RuntimeError(
                "Source and target IDs are identical. "
                "Source will not be changed."
            )

        print(
            f"Existing published Script found: {target_id}"
        )

        # Republish an existing published app.
        publish_payload = {
            "data": "source",
            "targetId": target_id,
            "checkOriginAppId": False,
            "attributes": {
                "name": APP_NAME,
            }
        }

        print("Republishing Script to Managed Space...")

        response = api_request(
            "PUT",
            f"/api/v1/apps/{urllib.parse.quote(SCRIPT_ID, safe='')}/publish",
            publish_payload
        )

    else:

        # First-time publish to Managed Space.
        publish_payload = {
            "data": "source",
            "moveApp": False,
            "spaceId": TARGET_SPACE_ID,
            "attributes": {
                "name": APP_NAME,
            }
        }

        print("Publishing Script to Managed Space...")

        response = api_request(
            "POST",
            f"/api/v1/apps/{urllib.parse.quote(SCRIPT_ID, safe='')}/publish",
            publish_payload
        )

    attributes = response.get("attributes", response)

    published_id = attributes.get("id")

    if not published_id:
        raise RuntimeError(
            "Qlik publish API did not return a published "
            "Script ID. Check the API response and target space."
        )

    print("\nManaged Space publish request successful.")
    print(f"Published Script ID: {published_id}")


# =========================================================
# GITHUB ACTIONS OUTPUT
# =========================================================

def write_github_output():

    output_file = os.getenv("GITHUB_OUTPUT")

    if not output_file:
        return

    with open(
        output_file,
        "a",
        encoding="utf-8"
    ) as file:

        file.write("deployment_status=success\n")
        file.write(f"target_env={TARGET_ENV}\n")
        file.write(f"script_name={APP_NAME}\n")


# =========================================================
# MAIN DEPLOYMENT
# =========================================================

def deploy_qvs():

    print("=" * 55)
    print("QLIK QVS SCRIPT DEPLOYMENT")
    print("=" * 55)

    validate_environment()

    validate_source_script()

    if TARGET_ENV in ("SBX", "DEV"):

        deploy_to_shared_space()

    elif TARGET_ENV in ("UAT", "PROD"):

        deploy_to_managed_space()

    else:

        raise RuntimeError(
            f"Unsupported deployment environment: {TARGET_ENV}"
        )

    write_github_output()

    print("\n" + "=" * 55)
    print("QVS DEPLOYMENT COMPLETED SUCCESSFULLY")
    print("=" * 55)


# =========================================================
# EXECUTION
# =========================================================

if __name__ == "__main__":

    try:
        deploy_qvs()

    except Exception as error:

        print("\n" + "=" * 55)
        print("QVS DEPLOYMENT FAILED")
        print("=" * 55)

        print(str(error))

        sys.exit(1)
