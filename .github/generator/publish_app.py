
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
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Configuration not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def api_request(url, token, method="GET", body=None):

    data = None

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json"
    }

    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method
    )

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:

        response_data = response.read().decode("utf-8")

        if not response_data:
            return {}

        return json.loads(response_data)


def get_apps(tenant, token, space_id):

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100
    })

    url = f"{tenant}/api/v1/items?{params}"

    result = api_request(url, token)

    return result.get("data", [])


def find_dev_app(tenant, token, space_id, app_name):

    print("\nSearching application in DEV Space...")

    apps = get_apps(
        tenant,
        token,
        space_id
    )

    matching_apps = []

    for app in apps:

        attributes = app.get("resourceAttributes", {})

        name = (
            attributes.get("name")
            or app.get("name")
        )

        app_id = (
            attributes.get("id")
            or app.get("resourceId")
        )

        if name == app_name and app_id:
            matching_apps.append(app_id)

    if len(matching_apps) == 0:
        raise RuntimeError(
            f"Application '{app_name}' not found in DEV Space."
        )

    if len(matching_apps) > 1:
        raise RuntimeError(
            "Multiple matching applications found in DEV."
        )

    return matching_apps[0]


def find_uat_app(tenant, token, space_id, source_app_id):

    print("\nChecking existing UAT application...")

    apps = get_apps(
        tenant,
        token,
        space_id
    )

    for app in apps:

        attributes = app.get("resourceAttributes", {})

        origin_id = attributes.get("originAppId")

        if origin_id == source_app_id:

            return (
                attributes.get("id")
                or app.get("resourceId")
            )

    return None


def publish_app(
    tenant,
    token,
    source_app_id,
    app_name,
    uat_space_id,
    existing_uat_app_id
):

    publish_url = (
        f"{tenant}/api/v1/apps/"
        f"{source_app_id}/publish"
    )

    if existing_uat_app_id:

        print("\nExisting UAT application found.")
        print("Starting republish...")

        body = {
            "targetId": existing_uat_app_id,
            "checkOriginAppId": False
        }

        result = api_request(
            publish_url,
            token,
            method="PUT",
            body=body
        )

        return (
            result.get("attributes", {}).get("id")
            or existing_uat_app_id,
            "REPUBLISHED"
        )

    print("\nFirst-time publishing to UAT...")

    body = {
        "spaceId": uat_space_id,
        "attributes": {
            "name": app_name
        }
    }

    result = api_request(
        publish_url,
        token,
        method="POST",
        body=body
    )

    published_app_id = (
        result.get("attributes", {}).get("id")
        or result.get("id")
    )

    if not published_app_id:
        raise RuntimeError(
            "Qlik API did not return the published App ID."
        )

    return published_app_id, "PUBLISHED"


def write_github_output(values):

    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    with open(
        github_output,
        "a",
        encoding="utf-8"
    ) as file:

        for key, value in values.items():
            file.write(f"{key}={value}\n")


def main():

    config = load_config()

    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")

    if not tenant or not token:
        raise RuntimeError(
            "QLIK_TENANT_URL or QLIK_ACCESS_TOKEN is missing."
        )

    project = config.get("project", {})
    space_ids = config.get("space_ids", {})

    app_name = project.get("base_app")
    dev_space_id = space_ids.get("DEV")
    uat_space_id = space_ids.get("UAT")

    if not app_name:
        raise ValueError(
            "Base application name missing in config."
        )

    if not dev_space_id or not uat_space_id:
        raise ValueError(
            "DEV or UAT Space ID missing in config."
        )

    print("=" * 55)
    print("Starting Qlik DEV to UAT Publishing")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"DEV Space ID: {dev_space_id}")
    print(f"UAT Space ID: {uat_space_id}")

    # STEP 1: Find DEV Application

    dev_app_id = find_dev_app(
        tenant,
        token,
        dev_space_id,
        app_name
    )

    print(f"DEV App ID: {dev_app_id}")

    # STEP 2: Find Existing UAT Application

    uat_app_id = find_uat_app(
        tenant,
        token,
        uat_space_id,
        dev_app_id
    )

    # STEP 3: Publish or Republish

    deployed_app_id, action = publish_app(
        tenant,
        token,
        dev_app_id,
        app_name,
        uat_space_id,
        uat_app_id
    )

    # STEP 4: GitHub Outputs

    write_github_output({
        "dev_app_id": dev_app_id,
        "uat_app_id": deployed_app_id,
        "action": action
    })

    print("\n" + "=" * 55)
    print("UAT PUBLISHING COMPLETED")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Action: {action}")
    print(f"DEV App ID: {dev_app_id}")
    print(f"UAT App ID: {deployed_app_id}")
    print(f"UAT Space ID: {uat_space_id}")


if __name__ == "__main__":

    try:
        main()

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
