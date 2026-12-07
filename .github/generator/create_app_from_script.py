
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

import requests


TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "").strip()

TIMEOUT = 120

SPACES = {
    "SBX": "6b07e76a3cb3d1a70bf4f769",
    "DEV": "6b07e72749b620f2cf60c3fd",
}


def fail(message):
    raise RuntimeError(message)


def qlik_api(method, endpoint, **kwargs):
    url = f"{TENANT_URL}{endpoint}"

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    response = requests.request(
        method,
        url,
        headers=headers,
        timeout=TIMEOUT,
        **kwargs
    )

    if not response.ok:
        try:
            error = response.json()
        except ValueError:
            error = response.text

        fail(
            f"Qlik API Error: HTTP {response.status_code}: {error}"
        )

    if not response.content:
        return {}

    return response.json()


def load_request():

    event_path = os.getenv("GITHUB_EVENT_PATH")

    if not event_path or not Path(event_path).exists():
        fail("GitHub event file not found.")

    with open(event_path, "r", encoding="utf-8") as file:
        event = json.load(file)

    issue = event.get("issue", {})

    if not issue.get("title", "").startswith("[PORTAL CREATE]"):
        fail("Invalid Create Application request.")

    try:
        payload = json.loads(issue.get("body", ""))
    except json.JSONDecodeError:
        fail("Invalid JSON in portal request.")

    required_fields = [
        "operation",
        "source_space_id",
        "script_id",
        "script_name",
        "app_name",
        "target_space_id",
    ]

    for field in required_fields:
        if not str(payload.get(field, "")).strip():
            fail(f"Missing required field: {field}")

    if payload["operation"] != "CREATE_APP":
        fail("Invalid operation.")

    return payload


def validate_spaces(payload):

    source_id = str(payload["source_space_id"]).strip()
    target_id = str(payload["target_space_id"]).strip()

    if source_id not in SPACES.values():
        fail("Invalid source Shared Space.")

    if target_id not in SPACES.values():
        fail("Invalid target Shared Space.")

    return source_id, target_id


def validate_script(script_id, source_space_id, script_name):

    metadata = qlik_api(
        "GET",
        f"/api/v1/data-files/{quote(script_id, safe='')}"
    )

    if metadata.get("folder"):
        fail("Selected item is a folder, not a script.")

    if str(metadata.get("spaceId", "")) != source_space_id:
        fail("Selected script does not belong to source space.")

    actual_name = metadata.get("name", "")

    if not actual_name.lower().endswith(".qvs"):
        fail("Selected file is not a QVS script.")

    if actual_name.casefold() != script_name.casefold():
        fail("Script name does not match selected file.")

    return actual_name


def create_qlik_app(app_name, target_space_id):

    body = {
        "attributes": {
            "name": app_name,
            "spaceId": target_space_id,
            "usage": "ANALYTICS",
            "locale": "en-US",
            "description": (
                "Created through Qlik Deployment Portal. "
                "Automatic reload disabled."
            )
        }
    }

    result = qlik_api(
        "POST",
        "/api/v1/apps",
        json=body
    )

    attributes = result.get("attributes", {})

    app_id = attributes.get("id") or result.get("id")

    if not app_id:
        fail("Qlik did not return the new Application ID.")

    return app_id


def save_script(app_id, script_name):

    # Reference the existing QVS file through the
    # target Shared Space's DataFiles connection.
    script = (
        f"$(Must_Include=lib://DataFiles/{script_name});"
    )

    body = {
        "script": script,
        "versionMessage": (
            "Initial script added through Deployment Portal. "
            "Reload not executed."
        )
    }

    qlik_api(
        "POST",
        f"/api/v1/apps/{quote(app_id, safe='')}/scripts",
        json=body
    )


def write_output(name, value):

    output_file = os.getenv("GITHUB_OUTPUT")

    if output_file:
        with open(output_file, "a", encoding="utf-8") as file:
            file.write(f"{name}={value}\n")


def main():

    if not TENANT_URL or not ACCESS_TOKEN:
        fail("QLIK_TENANT_URL or QLIK_ACCESS_TOKEN is missing.")

    payload = load_request()

    source_id, target_id = validate_spaces(payload)

    app_name = str(payload["app_name"]).strip()
    script_id = str(payload["script_id"]).strip()
    script_name = str(payload["script_name"]).strip()

    if len(app_name) > 150:
        fail("Application name is too long.")

    print("Validating selected QVS script...")

    actual_script_name = validate_script(
        script_id,
        source_id,
        script_name
    )

    print("Selected script:", actual_script_name)

    print("Creating new Qlik Application...")

    app_id = create_qlik_app(
        app_name,
        target_id
    )

    print("Application created:", app_id)

    try:
        print("Saving script in new Application...")

        save_script(
            app_id,
            actual_script_name
        )

    except Exception:
        print("Script save failed. Cleaning up empty Application.")

        try:
            qlik_api(
                "DELETE",
                f"/api/v1/apps/{quote(app_id, safe='')}"
            )
        except Exception as cleanup_error:
            print("Cleanup warning:", cleanup_error)

        raise

    print("--------------------------------")
    print("APPLICATION CREATED SUCCESSFULLY")
    print("Application Name:", app_name)
    print("Application ID:", app_id)
    print("Source Space:", source_id)
    print("Target Space:", target_id)
    print("Script Saved: YES")
    print("Automatic Reload: NO")
    print("--------------------------------")

    write_output("app_id", app_id)
    write_output("app_name", app_name)
    write_output("target_space_id", target_id)


if __name__ == "__main__":

    try:
        main()

    except Exception as error:
        print(f"CREATE APPLICATION FAILED: {error}", file=sys.stderr)
        sys.exit(1)
