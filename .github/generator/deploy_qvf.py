
import json
import os
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"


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

    return path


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

        for item in result.get("data", []):
            name = item.get("name")
            item_space = item.get("spaceId")
            app_id = item.get("resourceId")

            if (
                name == app_name
                and item_space == space_id
                and app_id
            ):
                matching_apps.append({
                    "id": app_id,
                    "name": name
                })

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        if next_link and next_link.startswith("/"):
            next_url = f"{tenant}{next_link}"
        else:
            next_url = next_link

    return matching_apps


def delete_existing_app(tenant, token, app_id):
    print("\nExisting application detected.")
    print(f"Existing App ID: {app_id}")

    print("Deleting existing application...")

    delete_url = f"{tenant}/api/v1/apps/{app_id}"

    api_request(
        delete_url,
        token,
        method="DELETE"
    )

    print("Delete request completed.")

    # Wait for Qlik Cloud to process deletion.
    print("Waiting for deletion processing...")
    time.sleep(10)


def import_qvf(tenant, token, qvf_file, space_id, app_name):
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

    result = api_request(
        import_url,
        token,
        method="POST",
        data=qvf_data,
        content_type="application/octet-stream"
    )

    attributes = result.get("attributes", {})
    deployed_app_id = attributes.get("id")

    if not deployed_app_id:
        deployed_app_id = result.get("id")

    if not deployed_app_id:
        raise RuntimeError(
            "Qlik did not return the imported App ID."
        )

    deployed_app_name = attributes.get(
        "name",
        result.get("name", app_name)
    )

    return deployed_app_id, deployed_app_name


def write_github_output(app_id, target_space_id, target_env):
    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    with open(github_output, "a", encoding="utf-8") as file:
        file.write(f"app_id={app_id}\n")
        file.write(f"target_space_id={target_space_id}\n")
        file.write(f"environment={target_env}\n")


def deploy_qvf():
    config = load_config()

    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")

    target_env = os.environ.get(
        "TARGET_ENV", "CUSTOM"
    ).upper()

    target_space_id = os.environ.get("TARGET_SPACE_ID")

    if not tenant or not token:
        raise RuntimeError(
            "Qlik tenant URL or API Key is missing."
        )

    # Backward compatibility with configured environments.
    if not target_space_id:
        target_space_id = config.get(
            "space_ids", {}
        ).get(target_env)

    if not target_space_id:
        raise ValueError(
            "TARGET_SPACE_ID is missing."
        )

    app_name = os.environ.get("APP_NAME")

    if not app_name:
        app_name = config["project"]["base_app"]

    if not app_name.strip():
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
        old_app_id = existing_apps[0]["id"]

        print(
            f"\nExisting application found: {app_name}"
        )

        delete_existing_app(
            tenant,
            token,
            old_app_id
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
            "utf-8", errors="replace"
        )

        print(f"HTTP Status: {error.code}")
        print(f"Qlik API Error: {error_body}")

        sys.exit(1)

    except Exception as error:
        print(f"\nERROR: {error}")
        sys.exit(1)
