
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

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:

        return json.loads(
            response.read().decode("utf-8")
        )


def get_paginated_data(url, token):

    all_items = []
    visited_urls = set()

    while url:

        if url in visited_urls:
            raise RuntimeError(
                "Repeated pagination URL detected."
            )

        visited_urls.add(url)

        result = api_request(url, token)

        all_items.extend(result.get("data", []))

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        if next_link and next_link.startswith("/"):
            url = f"{os.environ['QLIK_TENANT_URL'].rstrip('/')}{next_link}"
        else:
            url = next_link

    return all_items


def get_spaces(tenant, token):

    print("\nFetching Qlik Shared Spaces...")

    params = urllib.parse.urlencode({
        "limit": 100
    })

    url = f"{tenant}/api/v1/spaces?{params}"

    items = get_paginated_data(url, token)

    spaces = []

    for item in items:

        space_id = item.get("id")
        space_name = item.get("name")

        if not space_id or not space_name:
            continue

        spaces.append({
            "id": space_id,
            "name": space_name,
            "type": item.get("type", "")
        })

    spaces.sort(key=lambda x: x["name"].lower())

    print(f"Total Spaces Found: {len(spaces)}")

    for space in spaces:
        print(
            f"Space: {space['name']} | "
            f"ID: {space['id']} | "
            f"Type: {space['type']}"
        )

    return spaces


def get_apps(tenant, token, space_id):

    print("\nFetching Applications from selected Space...")

    params = urllib.parse.urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100
    })

    url = f"{tenant}/api/v1/items?{params}"

    items = get_paginated_data(url, token)

    apps = []

    for item in items:

        attributes = item.get("resourceAttributes", {})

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

        if (
            app_id
            and app_name
            and item_space_id == space_id
        ):

            apps.append({
                "id": app_id,
                "name": app_name,
                "space_id": item_space_id
            })

    apps.sort(key=lambda x: x["name"].lower())

    print(f"Total Applications Found: {len(apps)}")

    for app in apps:
        print(
            f"Application: {app['name']} | "
            f"ID: {app['id']}"
        )

    return apps


def write_output(key, value):

    github_output = os.environ.get("GITHUB_OUTPUT")

    if not github_output:
        return

    delimiter = "GH_OUTPUT_DELIMITER"

    with open(
        github_output,
        "a",
        encoding="utf-8"
    ) as file:

        file.write(f"{key}<<{delimiter}\n")
        file.write(json.dumps(value))
        file.write(f"\n{delimiter}\n")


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
    print("QLIK SPACE AND APPLICATION DISCOVERY")
    print("=" * 55)

    # STEP 1: Fetch available Spaces

    spaces = get_spaces(tenant, token)

    if not spaces:
        raise RuntimeError(
            "No accessible Qlik Spaces found."
        )

    # STEP 2: Return Space list

    write_output("spaces_json", spaces)

    # STEP 3: Fetch Apps when Source Space is selected

    if source_space_id:

        selected_space = next(
            (
                space for space in spaces
                if space["id"] == source_space_id
            ),
            None
        )

        if not selected_space:
            raise ValueError(
                "Selected Source Space is not accessible."
            )

        print(
            f"\nSelected Source Space: "
            f"{selected_space['name']}"
        )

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
