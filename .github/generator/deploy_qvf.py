
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "")

APP_ID = os.getenv("APP_ID", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()

APP_NAME = os.getenv("APP_NAME", "").strip()
SCRIPT_NAME = os.getenv("SCRIPT_NAME", "").strip()

ALLOWED_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def api_request(endpoint, method="GET", body=None):
    url = TENANT_URL + endpoint

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json"
    }

    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            content = response.read()

            if not content:
                return {}

            return json.loads(content.decode("utf-8"))

    except urllib.error.HTTPError as error:
        message = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise RuntimeError(
            f"Qlik API HTTP {error.code}: {message}"
        ) from error


def validate_inputs():
    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "APP_ID": APP_ID,
        "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
        "TARGET_SPACE_ID": TARGET_SPACE_ID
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

    if SOURCE_SPACE_ID == TARGET_SPACE_ID:
        raise ValueError(
            "Source and target spaces cannot be the same."
        )


def get_target_environment(config):
    spaces = config.get("space_ids", {})

    matches = [
        environment
        for environment, space_id in spaces.items()
        if space_id == TARGET_SPACE_ID
    ]

    if len(matches) != 1:
        raise ValueError(
            "Target Space ID is not uniquely configured."
        )

    target_env = matches[0].upper()

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise ValueError(
            f"Unsupported target environment: {target_env}"
        )

    return target_env


def get_script_file():
    configured_path = os.getenv(
        "QVS_FILE_PATH", ""
    ).strip()

    if configured_path:
        path = Path(configured_path)

        if not path.is_absolute():
            path = ROOT / path

        if not path.is_file() or path.suffix.lower() != ".qvs":
            raise FileNotFoundError(
                f"QVS file not found: {path}"
            )

        return path

    search_root = ROOT / "qvs"

    if not search_root.exists():
        raise FileNotFoundError(
            f"QVS directory not found: {search_root}"
        )

    files = list(search_root.rglob("*.qvs"))

    if len(files) != 1:
        raise RuntimeError(
            f"Expected exactly one QVS file in {search_root}, "
            f"found {len(files)}. Set QVS_FILE_PATH."
        )

    return files[0]


def get_catalog_scripts(space_id):
    query = urllib.parse.urlencode({
        "resourceType": "qvsscript",
        "spaceId": space_id,
        "limit": 100
    })

    response = api_request(
        f"/api/v1/items?{query}"
    )

    return response.get("data", [])


def get_script_id(item):
    attributes = item.get("resourceAttributes", {})

    return (
        attributes.get("id")
        or item.get("id")
        or item.get("resourceId")
    )


def get_script_name(item):
    attributes = item.get("resourceAttributes", {})

    return (
        attributes.get("name")
        or item.get("name")
        or attributes.get("fileName")
    )


def deploy_shared_script(script_path, target_space_id):
    """
    Catalog Script deployment requires a Qlik-supported
    Catalog Script upload/update endpoint.

    The generic item listing endpoint does not itself
    provide an upload operation. Stop rather than claim
    that a script has been deployed.
    """

    existing_scripts = get_catalog_scripts(
        target_space_id
    )

    print(
        f"Catalog scripts found in target space: "
        f"{len(existing_scripts)}"
    )

    matching_scripts = [
        item for item in existing_scripts
        if get_script_name(item) == script_path.name
    ]

    if len(matching_scripts) > 1:
        raise RuntimeError(
            "Multiple scripts with the same name were found. "
            "Deployment stopped."
        )

    raise RuntimeError(
        "QVS upload/update has not been implemented. "
        "The Qlik Catalog Script upload API and payload "
        "must be confirmed for this tenant before deployment. "
        "No existing script was changed."
    )


def main():
    validate_inputs()

    config = load_config()

    target_env = get_target_environment(config)

    script_path = get_script_file()

    print("========== QLIK QVS DEPLOYMENT ==========")
    print(f"Script File : {script_path.name}")
    print(f"Source Space: {SOURCE_SPACE_ID}")
    print(f"Target Space: {TARGET_SPACE_ID}")
    print(f"Target Env  : {target_env}")
    print("=========================================")

    if target_env in {"UAT", "PROD"}:
        raise RuntimeError(
            f"{target_env} is a Managed Space. "
            "Direct QVS deployment is not supported "
            "by this implementation."
        )

    if target_env not in {"SBX", "DEV"}:
        raise RuntimeError(
            f"Unsupported target environment: {target_env}"
        )

    deploy_shared_script(
        script_path,
        TARGET_SPACE_ID
    )


if __name__ == "__main__":
    try:
        main()

    except Exception as error:
        print("\nQVS DEPLOYMENT FAILED")
        print(str(error))
        sys.exit(1)
