from pathlib import Path

code = r'''import json
import os
import sys
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "").strip()

APP_ID = os.getenv("APP_ID", "").strip()
APP_NAME = os.getenv("APP_NAME", os.getenv("SCRIPT_NAME", "")).strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()

ALLOWED_SOURCE_ENVIRONMENTS = {"SBX", "DEV"}
ALLOWED_TARGET_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}
TIMEOUT = 90


def stop(message):
    raise SystemExit(f"ERROR: {message}")


def load_config():
    if not CONFIG_PATH.is_file():
        stop(f"Configuration file not found: {CONFIG_PATH}")

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        stop(f"Unable to read pipeline configuration: {exc}")


def validate_inputs(config):
    missing = [
        name
        for name, value in {
            "QLIK_TENANT_URL": TENANT_URL,
            "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
            "APP_ID": APP_ID,
            "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
            "TARGET_SPACE_ID": TARGET_SPACE_ID,
        }.items()
        if not value
    ]
    if missing:
        stop("Missing required environment variables: " + ", ".join(missing))

    spaces = config.get("space_ids", {})
    source_matches = [
        env for env, space_id in spaces.items()
        if space_id == SOURCE_SPACE_ID
    ]
    target_matches = [
        env for env, space_id in spaces.items()
        if space_id == TARGET_SPACE_ID
    ]

    if len(source_matches) != 1:
        stop("SOURCE_SPACE_ID is not uniquely configured in pipeline_config.json.")
    if len(target_matches) != 1:
        stop("TARGET_SPACE_ID is not uniquely configured in pipeline_config.json.")

    source_env = source_matches[0].upper()
    target_env = target_matches[0].upper()

    if source_env not in ALLOWED_SOURCE_ENVIRONMENTS:
        stop("QVS source must be SBX or DEV.")
    if target_env not in ALLOWED_TARGET_ENVIRONMENTS:
        stop("Target must be SBX, DEV, UAT or PROD.")
    if SOURCE_SPACE_ID == TARGET_SPACE_ID:
        stop("Source and target spaces cannot be the same.")

    return source_env, target_env


def api_request(method, path, *, params=None, files=None):
    url = f"{TENANT_URL}{path}"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    try:
        response = requests.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            files=files,
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        stop(f"Qlik API request failed: {exc}")

    if not response.ok:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text[:2000]
        stop(
            f"Qlik API returned HTTP {response.status_code} "
            f"for {method} {path}: {detail}"
        )

    if response.status_code == 204 or not response.content:
        return {}

    try:
        return response.json()
    except ValueError:
        stop(f"Qlik API returned a non-JSON response for {method} {path}.")


def get_source_file():
    source = api_request("GET", f"/api/v1/data-files/{APP_ID}")

    if source.get("folder") is True:
        stop("The selected APP_ID points to a folder, not a QVS file.")

    actual_source_space = source.get("spaceId")
    if actual_source_space != SOURCE_SPACE_ID:
        stop(
            "Selected QVS file does not belong to the selected source space. "
            f"Expected {SOURCE_SPACE_ID}, received {actual_source_space}."
        )

    source_name = source.get("name") or source.get("baseName")
    if not source_name:
        stop("Qlik did not return a name for the selected QVS file.")

    if not source_name.lower().endswith(".qvs"):
        stop(f"Selected file is not a .qvs file: {source_name}")

    if APP_NAME:
        supplied_name = Path(APP_NAME).name
        actual_name = Path(source_name).name
        if supplied_name.lower() != actual_name.lower():
            stop(
                "APP_NAME does not match the selected QVS file. "
                f"Portal sent '{APP_NAME}', Qlik returned '{source_name}'."
            )

    return source


def get_datafile_connection(space_id):
    result = api_request(
        "GET",
        "/api/v1/data-files/connections",
        params={"spaceId": space_id},
    )

    if isinstance(result, list):
        connections = result
    else:
        connections = result.get("data", [])

    matching = [
        item for item in connections
        if item.get("space") == space_id or item.get("spaceId") == space_id
    ]

    if not matching and len(connections) == 1:
        matching = connections

    if len(matching) != 1:
        stop(
            f"Could not uniquely identify the DataFiles connection "
            f"for space {space_id}."
        )

    connection_id = matching[0].get("id")
    if not connection_id:
        stop(f"DataFiles connection ID is missing for space {space_id}.")

    return connection_id


def find_target_file(connection_id, file_name):
    result = api_request(
        "GET",
        "/api/v1/data-files",
        params={
            "connectionId": connection_id,
            "name": file_name,
            "limit": 1000,
            "includeFolders": "false",
        },
    )

    files_list = result.get("data", []) if isinstance(result, dict) else []
    matches = [
        item for item in files_list
        if item.get("name", "").casefold() == file_name.casefold()
        and item.get("folder") is not True
    ]

    if len(matches) > 1:
        stop(
            f"Multiple target files named '{file_name}' were found. "
            "No file was changed."
        )

    return matches[0] if matches else None


def copy_source_to_target(source_id, source_name, target_connection_id, target_file):
    payload = {
        "name": source_name,
        "sourceId": source_id,
        "connectionId": target_connection_id,
    }

    # Qlik Data Files API copies the source file into the target DataFiles
    # connection. PUT replaces an existing target file; POST creates a new one.
    multipart = {
        "Json": (
            None,
            json.dumps(payload),
            "application/json",
        )
    }

    if target_file:
        target_id = target_file.get("id")
        if not target_id:
            stop("The existing target file did not contain an ID.")

        result = api_request(
            "PUT",
            f"/api/v1/data-files/{target_id}",
            files=multipart,
        )
        action = "REPLACED"
    else:
        result = api_request(
            "POST",
            "/api/v1/data-files",
            files=multipart,
        )
        action = "CREATED"

    return action, result


def main():
    config = load_config()
    source_env, target_env = validate_inputs(config)

    print("=" * 58)
    print("QLIK QVS DEPLOYMENT")
    print("=" * 58)
    print(f"Source environment : {source_env}")
    print(f"Target environment : {target_env}")
    print(f"Source space ID   : {SOURCE_SPACE_ID}")
    print(f"Target space ID   : {TARGET_SPACE_ID}")
    print(f"Selected QVS ID   : {APP_ID}")

    source = get_source_file()
    source_name = source.get("name") or source.get("baseName")
    print(f"Source QVS file   : {source_name}")

    target_connection_id = get_datafile_connection(TARGET_SPACE_ID)
    existing_target = find_target_file(target_connection_id, source_name)

    if existing_target:
        print(
            "Existing target file found. It will be replaced; "
            "the source file will remain unchanged."
        )
    else:
        print("No matching target file found. A new target file will be created.")

    action, result = copy_source_to_target(
        source_id=APP_ID,
        source_name=source_name,
        target_connection_id=target_connection_id,
        target_file=existing_target,
    )

    print("-" * 58)
    print(f"QVS {action} successfully.")
    print(f"File name : {result.get('name', source_name)}")
    print(f"Target ID : {result.get('id', 'not returned')}")
    print(f"Target env: {target_env}")
    print("Source QVS file was not deleted, renamed or modified.")
    print("=" * 58)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop("Deployment cancelled by user.")
'''
path = Path("/mnt/data/deploy_qvs.py")
path.write_text(code, encoding="utf-8")
import py_compile
py_compile.compile(str(path), doraise=True)
print(f"Created and syntax-checked: {path}")
