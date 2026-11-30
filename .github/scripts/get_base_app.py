
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github/config/pipeline_config.json"

SOURCE_ENV = "SBX"


def load_config():

    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Configuration not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def api_request(url, token):

    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json"
        },
        method="GET"
    )

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:

        return json.loads(
            response.read().decode("utf-8")
        )


def find_base_app(tenant, token, app_name, space_id):

    print("\nSearching Base Application...")
    print(f"Expected App Name: {app_name}")
    print(f"Source Environment: {SOURCE_ENV}")
    print(f"Source Space ID: {space_id}")

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "name": app_name,
        "limit": 100,
        "noActions": "true"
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

        result = api_request(
            next_url,
            token
        )

        items = result.get("data", [])

        print(f"API Returned Items: {len(items)}")

        for item in items:

            name = item.get("name")
            resource_type = item.get("resourceType")
            resource_id = item.get("resourceId")
            item_space_id = item.get("spaceId")

            print(
                f"Found Item: Name = {name} | "
                f"Resource Type = {resource_type} | "
                f"Space Match = {item_space_id == space_id}"
            )

            if (
                name == app_name
                and resource_type == "app"
                and item_space_id == space_id
                and resource_id
            ):

                matching_apps.append({
                    "name": name,
                    "app_id": resource_id,
                    "space_id": item_space_id
                })

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        next_url = next_link

    if not matching_apps:

        raise RuntimeError(
            f"Base application '{app_name}' "
            f"not found in {SOURCE_ENV} Space."
        )

    if len(matching_apps) > 1:

        raise RuntimeError(
            f"Multiple applications named '{app_name}' "
            f"found in {SOURCE_ENV} Space. "
            "Please resolve duplicate applications."
        )

    return matching_apps[0]


def write_github_output(app_id):

    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    with open(
        github_output,
        "a",
        encoding="utf-8"
    ) as file:

        file.write(f"app_id={app_id}\n")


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
    source_space_id = space_ids.get(SOURCE_ENV)

    if not app_name:
        raise ValueError(
            "Base application name missing in config."
        )

    if not source_space_id:
        raise ValueError(
            f"{SOURCE_ENV} Space ID missing in config."
        )

    print("=" * 55)
    print("Qlik Base Application Discovery")
    print("=" * 55)

    app = find_base_app(
        tenant,
        token,
        app_name,
        source_space_id
    )

    app_id = app["app_id"]

    write_github_output(app_id)

    print("\n" + "=" * 55)
    print("BASE APPLICATION FOUND")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Application ID: {app_id}")
    print(f"Source Environment: {SOURCE_ENV}")
    print(f"Source Space ID: {source_space_id}")

    print("\nBase Application Discovery Successful.")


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
