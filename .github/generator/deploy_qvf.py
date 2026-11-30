
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github/config/pipeline_config.json"


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def get_qvf_file():
    qvf_path = os.environ.get("QVF_PATH")

    if qvf_path:
        path = Path(qvf_path)
        if not path.is_absolute():
            path = ROOT / path
    else:
        files = list((ROOT / "dist").glob("*.qvf"))

        if not files:
            raise FileNotFoundError("No QVF artifact found.")

        path = max(files, key=lambda p: p.stat().st_mtime)

    if not path.exists() or path.suffix.lower() != ".qvf":
        raise FileNotFoundError(f"Invalid QVF file: {path}")

    return path


def api_request(url, token, method="GET", data=None,
                content_type="application/json"):

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": content_type
    }

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            body = response.read().decode("utf-8", errors="replace")
            return json.loads(body) if body else {}

    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")

        print(f"\nHTTP Status: {error.code}")
        print(f"API URL: {url}")
        print(f"API Response: {body}")

        raise RuntimeError(
            f"Qlik API request failed: HTTP {error.code}"
        )


def import_qvf(tenant, token, shared_space_id, app_name, qvf_file):

    print("\nSTEP 1: Importing QVF into UAT Shared Space")

    params = urllib.parse.urlencode({
        "spaceId": shared_space_id
    })

    url = f"{tenant}/api/v1/apps/import?{params}"

    with open(qvf_file, "rb") as file:
        qvf_data = file.read()

    result = api_request(
        url,
        token,
        method="POST",
        data=qvf_data,
        content_type="application/octet-stream"
    )

    attributes = result.get("attributes", {})
    app_id = attributes.get("id")

    if not app_id:
        raise RuntimeError(
            f"Import response did not contain App ID: {result}"
        )

    print("QVF Import Successful.")
    print(f"Imported App: {attributes.get('name', app_name)}")
    print(f"Staged App ID: {app_id}")

    return app_id


def get_published_app(tenant, token, managed_space_id, app_name):

    print("\nChecking existing UAT published application...")

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": managed_space_id,
        "limit": 100
    })

    url = f"{tenant}/api/v1/items?{params}"

    result = api_request(url, token)

    for item in result.get("data", []):
        if item.get("name") == app_name:
            return item.get("resourceId")

    return None


def publish_app(tenant, token, staged_app_id,
                managed_space_id, app_name):

    print("\nSTEP 2: Publishing application to UAT Managed Space")

    existing_app_id = get_published_app(
        tenant,
        token,
        managed_space_id,
        app_name
    )

    if existing_app_id:

        print("Existing published application found.")
        print(f"Published App ID: {existing_app_id}")

        url = (
            f"{tenant}/api/v1/apps/"
            f"{staged_app_id}/publish"
        )

        payload = {
            "targetId": existing_app_id,
            "checkOriginAppId": False,
            "attributes": {
                "name": app_name
            }
        }

        result = api_request(
            url,
            token,
            method="PUT",
            data=json.dumps(payload).encode("utf-8")
        )

        print("Existing application republished.")

    else:

        print("No existing published application found.")
        print("Publishing as a new application...")

        url = (
            f"{tenant}/api/v1/apps/"
            f"{staged_app_id}/publish"
        )

        payload = {
            "spaceId": managed_space_id,
            "attributes": {
                "name": app_name,
                "description": ""
            }
        }

        result = api_request(
            url,
            token,
            method="POST",
            data=json.dumps(payload).encode("utf-8")
        )

        print("New application published.")

    attributes = result.get("attributes", {})

    published_app_id = attributes.get("id", existing_app_id)

    if not published_app_id:
        published_app_id = existing_app_id

    print(f"Published App ID: {published_app_id}")

    return published_app_id


def deploy_qvf():

    config = load_config()

    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")

    target_env = os.environ.get(
        "TARGET_ENV", "UAT"
    ).upper()

    if not tenant or not token:
        raise RuntimeError("Qlik credentials are missing.")

    space_ids = config.get("space_ids", {})
    environments = config.get("environments", [])

    if target_env not in environments:
        raise ValueError(f"Invalid environment: {target_env}")

    shared_space_id = space_ids.get("SBX")
    managed_space_id = space_ids.get(target_env)

    if not shared_space_id:
        raise ValueError("SBX Shared Space ID is missing.")

    if not managed_space_id:
        raise ValueError(
            f"{target_env} Managed Space ID is missing."
        )

    app_name = config["project"]["base_app"]
    qvf_file = get_qvf_file()

    print("=" * 55)
    print("Starting Qlik QVF Deployment")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Environment: {target_env}")
    print(f"Shared Space ID: {shared_space_id}")
    print(f"Managed Space ID: {managed_space_id}")
    print(f"Artifact: {qvf_file.name}")
    print(f"Artifact Size: {qvf_file.stat().st_size} bytes")

    staged_app_id = import_qvf(
        tenant,
        token,
        shared_space_id,
        app_name,
        qvf_file
    )

    published_app_id = publish_app(
        tenant,
        token,
        staged_app_id,
        managed_space_id,
        app_name
    )

    print("\n" + "=" * 55)
    print("QVF DEPLOYMENT SUCCESSFUL")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Environment: {target_env}")
    print(f"Staged App ID: {staged_app_id}")
    print(f"Published App ID: {published_app_id}")

    github_output = os.environ.get("GITHUB_OUTPUT")

    if github_output:
        with open(github_output, "a", encoding="utf-8") as file:
            file.write(f"app_id={published_app_id}\n")
            file.write(f"staged_app_id={staged_app_id}\n")
            file.write(f"environment={target_env}\n")


if __name__ == "__main__":

    try:
        deploy_qvf()

    except Exception as error:
        print(f"\nERROR: {error}")
        sys.exit(1)
