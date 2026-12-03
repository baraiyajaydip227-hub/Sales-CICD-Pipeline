
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def api_request(url, token):
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json"
        },
        method="GET"
    )

    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def get_paginated_data(url, token):
    all_items = []
    visited_urls = set()

    while url:
        if url in visited_urls:
            raise RuntimeError("Repeated pagination URL detected.")

        visited_urls.add(url)

        result = api_request(url, token)
        all_items.extend(result.get("data", []))

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        if next_link and next_link.startswith("/"):
            url = (
                os.environ["QLIK_TENANT_URL"].rstrip("/")
                + next_link
            )
        else:
            url = next_link

    return all_items


def write_output(key, value):
    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    delimiter = "GH_OUTPUT_DELIMITER"

    with open(github_output, "a", encoding="utf-8") as file:
        file.write(f"{key}<<{delimiter}\n")
        file.write(json.dumps(value))
        file.write(f"\n{delimiter}\n")


def get_spaces(tenant, token):
    print("\nFetching Qlik Spaces...")

    params = urllib.parse.urlencode({
        "limit": 100
    })

    url = f"{tenant}/api/v1/spaces?{params}"
    items = get_paginated_data(url, token)

    deployment_spaces = []
    shared_spaces = []

    for item in items:
        space_id = item.get("id")
        space_name = item.get("name")
        space_type = item.get("type", "")

        if not space_id or not space_name:
            continue

        space_type = str(space_type).lower()

        space = {
            "id": space_id,
            "name": space_name,
            "type": space_type
        }

        if space_type in ("shared", "managed"):
            deployment_spaces.append(space)

        if space_type == "shared":
            shared_spaces.append(space)

    deployment_spaces.sort(key=lambda x: x["name"].lower())
    shared_spaces.sort(key=lambda x: x["name"].lower())

    print(f"Total Deployment Spaces: {len(deployment_spaces)}")
    print(f"Available Source Shared Spaces: {len(shared_spaces)}")

    print("\nAvailable Deployment Spaces:")

    for space in deployment_spaces:
        print(
            f"Space: {space['name']} | "
            f"ID: {space['id']} | "
            f"Type: {space['type']}"
        )

    print("\nAvailable Source Shared Spaces:")

    for space in shared_spaces:
        print(
            f"Space: {space['name']} | "
            f"ID: {space['id']}"
        )

    return deployment_spaces, shared_spaces


# --------------------------------------------------
# APP (QVF) DISCOVERY
# --------------------------------------------------

def get_apps(tenant, token, space_id):
    print("\nFetching Applications from selected Source Space...")

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100
    })

    url = f"{tenant}/api/v1/items?{params}"
    items = get_paginated_data(url, token)

    apps_by_id = {}

    for item in items:
        attributes = item.get("resourceAttributes") or {}

        app_id = (
            attributes.get("id")
            or item.get("resourceId")
        )

        app_name = (
            attributes.get("name")
            or item.get("name")
        )

        item_space_id = (
            attributes.get("spaceId")
            or item.get("spaceId")
        )

        if not app_id or not app_name:
            continue

        if item_space_id != space_id:
            continue

        apps_by_id[app_id] = {
            "id": app_id,
            "name": app_name,
            "space_id": item_space_id
        }

    apps = sorted(
        apps_by_id.values(),
        key=lambda x: x["name"].lower()
    )

    print(f"Total Applications Found: {len(apps)}")

    for app in apps:
        print(
            f"Application: {app['name']} | "
            f"ID: {app['id']} | "
            f"Space ID: {app['space_id']}"
        )

    return apps


# --------------------------------------------------
# SCRIPT (QVS) DISCOVERY
# --------------------------------------------------

def get_scripts(tenant, token, space_id):
    print("\nFetching QVS Scripts from selected Source Space...")

    # Fetch catalog items from the selected space.
    # QVS files can be represented as data-file/catalog items,
    # so do not restrict this request to resourceType=script.

    params = urllib.parse.urlencode({
        "spaceId": space_id,
        "limit": 100
    })

    url = f"{tenant}/api/v1/items?{params}"
    items = get_paginated_data(url, token)

    scripts_by_id = {}

    for item in items:
        attributes = item.get("resourceAttributes") or {}

        script_name = (
            item.get("name")
            or attributes.get("name")
            or attributes.get("technicalName")
            or ""
        )

        technical_name = (
            attributes.get("technicalName")
            or ""
        )

        # Identify actual QVS files by extension.
        is_qvs = (
            script_name.lower().endswith(".qvs")
            or technical_name.lower().endswith(".qvs")
        )

        if not is_qvs:
            continue

        item_space_id = (
            item.get("spaceId")
            or attributes.get("spaceId")
        )

        if item_space_id != space_id:
            continue

        item_id = item.get("id")
        resource_id = item.get("resourceId")

        if not item_id and not resource_id:
            continue

        script_id = resource_id or item_id

        scripts_by_id[script_id] = {
            "id": script_id,
            "item_id": item_id,
            "resource_id": resource_id,
            "name": script_name,
            "space_id": item_space_id,
            "resource_type": item.get("resourceType", ""),
            "resource_sub_type": item.get("resourceSubType", "")
        }

    scripts = sorted(
        scripts_by_id.values(),
        key=lambda x: x["name"].lower()
    )

    print(f"Total QVS Scripts Found: {len(scripts)}")

    for script in scripts:
        print(
            f"Script: {script['name']} | "
            f"ID: {script['id']} | "
            f"Space ID: {script['space_id']} | "
            f"Resource Type: {script['resource_type']}"
        )

    return scripts


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():
    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")

    source_space_id = os.environ.get(
        "SOURCE_SPACE_ID", ""
    ).strip()

    if not tenant or not token:
        raise RuntimeError(
            "QLIK_TENANT_URL or QLIK_ACCESS_TOKEN is missing."
        )

    print("=" * 55)
    print("QLIK SPACE, APP AND SCRIPT DISCOVERY")
    print("=" * 55)

    # STEP 1: Fetch deployment and source Spaces

    deployment_spaces, shared_spaces = get_spaces(
        tenant,
        token
    )

    if not deployment_spaces:
        raise RuntimeError(
            "No accessible Shared or Managed Spaces found."
        )

    # STEP 2: Return deployment and source Space lists

    write_output("spaces_json", deployment_spaces)
    write_output("source_spaces_json", shared_spaces)

    # STEP 3: Validate selected Source Space

    if source_space_id:
        selected_space = next(
            (
                space for space in shared_spaces
                if space["id"] == source_space_id
            ),
            None
        )

        if not selected_space:
            raise ValueError(
                "Invalid Source Space. "
                "Select an accessible Shared Space only."
            )

        print(
            f"\nSelected Source Space: "
            f"{selected_space['name']}"
        )

        # STEP 4: Fetch Apps (QVF)

        apps = get_apps(
            tenant,
            token,
            source_space_id
        )

        write_output("apps_json", apps)

        if not apps:
            raise RuntimeError(
                "No applications found in selected Source Space."
            )

        # STEP 5: Fetch Scripts (QVS)

        scripts = get_scripts(
            tenant,
            token,
            source_space_id
        )

        write_output("scripts_json", scripts)

    print("\n" + "=" * 55)
    print("QLIK DISCOVERY COMPLETED")
    print("=" * 55)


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
