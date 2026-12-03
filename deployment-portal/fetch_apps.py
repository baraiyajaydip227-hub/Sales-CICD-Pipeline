
import json
import os
import sys
import urllib.request
import urllib.error
from urllib.parse import urlencode, urlparse, urljoin
from pathlib import Path


# ==========================================
# QLIK CONFIGURATION
# ==========================================

TENANT_URL = "https://52xj1t3hlziklhc.in.qlikcloud.com"

SPACES = {
    "SBX": "6b07e76a3cb3d1a70bf4f769",
    "DEV": "6b07e72749b620f2cf60c3fd"
}

API_KEY = os.environ.get("QLIK_API_KEY")

OUTPUT_FILE = Path(__file__).resolve().parent / "apps.json"


# ==========================================
# API REQUEST
# ==========================================

def api_request(url):

    parsed = urlparse(url)

    if (
        parsed.scheme != "https"
        or parsed.hostname != urlparse(TENANT_URL).hostname
    ):
        raise RuntimeError("Unexpected Qlik API URL.")

    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Accept": "application/json"
        },
        method="GET"
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(
                response.read().decode("utf-8")
            )

    except urllib.error.HTTPError as error:

        message = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise RuntimeError(
            f"Qlik API HTTP {error.code}: {message}"
        ) from error

    except urllib.error.URLError as error:

        raise RuntimeError(
            f"Qlik API connection failed: {error.reason}"
        ) from error


# ==========================================
# PAGINATION
# ==========================================

def get_paginated_data(url):

    all_items = []
    visited_urls = set()

    while url:

        if url in visited_urls:
            raise RuntimeError(
                "Duplicate pagination URL detected."
            )

        visited_urls.add(url)

        result = api_request(url)

        items = result.get("data", [])

        if not isinstance(items, list):
            raise RuntimeError(
                "Unexpected Qlik API response."
            )

        all_items.extend(items)

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        url = (
            urljoin(f"{TENANT_URL}/", next_link)
            if next_link else None
        )

    return all_items


# ==========================================
# FETCH APPS (QVF)
# ==========================================

def fetch_space_apps(space_name, space_id):

    print(f"\nFetching applications from {space_name}...")

    params = urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100,
        "noActions": "true"
    })

    url = f"{TENANT_URL}/api/v1/items?{params}"

    items = get_paginated_data(url)

    apps_by_id = {}

    for item in items:

        actual_app_id = item.get("resourceId")
        app_name = item.get("name")

        if not actual_app_id or not app_name:
            continue

        apps_by_id[actual_app_id] = {
            "id": actual_app_id,
            "name": app_name,
            "spaceId": space_id,
            "spaceName": space_name
        }

    applications = sorted(
        apps_by_id.values(),
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(applications)} "
        "applications found."
    )

    return applications


# ==========================================
# GET SPACE DATAFILES CONNECTION
# ==========================================

def get_space_datafiles_connection(space_name, space_id):

    print(
        f"\nFinding DataFiles connection for {space_name}..."
    )

    params = urlencode({
        "spaceId": space_id,
        "limit": 1000
    })

    url = (
        f"{TENANT_URL}/api/v1/data-files/connections?"
        f"{params}"
    )

    connections = get_paginated_data(url)

    matching_connections = [
        connection
        for connection in connections
        if connection.get("spaceId") == space_id
    ]

    if not matching_connections:
        raise RuntimeError(
            f"No DataFiles connection found for {space_name}."
        )

    connection = matching_connections[0]

    print(
        f"DataFiles connection found: "
        f"{connection.get('name')} | "
        f"ID: {connection.get('id')}"
    )

    return connection["id"]


# ==========================================
# FETCH SCRIPTS (QVS)
# ==========================================

def fetch_space_scripts(space_name, space_id):

    print(f"\nFetching QVS scripts from {space_name}...")

    connection_id = get_space_datafiles_connection(
        space_name,
        space_id
    )

    params = urlencode({
        "connectionId": connection_id,
        "limit": 1000,
        "allowInternalFiles": "false"
    })

    url = f"{TENANT_URL}/api/v1/data-files?{params}"

    files = get_paginated_data(url)

    scripts_by_id = {}

    for file_item in files:

        file_name = file_item.get("name", "")

        if not file_name.lower().endswith(".qvs"):
            continue

        if file_item.get("folder") is True:
            continue

        file_id = file_item.get("id")

        if not file_id:
            continue

        scripts_by_id[file_id] = {
            "id": file_id,
            "name": file_name,
            "spaceId": space_id,
            "spaceName": space_name,
            "connectionId": connection_id,
            "size": file_item.get("size", 0)
        }

    scripts = sorted(
        scripts_by_id.values(),
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(scripts)} "
        "QVS scripts found."
    )

    for script in scripts:

        print(
            f"Script: {script['name']} | "
            f"ID: {script['id']} | "
            f"Size: {script['size']}"
        )

    return scripts


# ==========================================
# MAIN
# ==========================================

def main():

    if not API_KEY:

        sys.exit(
            "ERROR: QLIK_API_KEY environment variable is missing."
        )

    all_data = {
        "tenant": TENANT_URL,
        "spaces": {}
    }

    for space_name, space_id in SPACES.items():

        print("\n" + "=" * 45)
        print(f"PROCESSING SPACE: {space_name}")
        print("=" * 45)

        # App (QVF)
        applications = fetch_space_apps(
            space_name,
            space_id
        )

        # Script (QVS)
        scripts = fetch_space_scripts(
            space_name,
            space_id
        )

        all_data["spaces"][space_name] = {
            "spaceId": space_id,
            "applications": applications,
            "scripts": scripts
        }

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            all_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n" + "=" * 45)
    print("QLIK APP AND SCRIPT EXPORT COMPLETED")
    print("=" * 45)

    for space_name, space_data in all_data["spaces"].items():

        print(f"\n{space_name}")
        print(
            f"Applications: "
            f"{len(space_data['applications'])}"
        )
        print(
            f"Scripts: "
            f"{len(space_data['scripts'])}"
        )

    print(f"\nOutput: {OUTPUT_FILE}")


if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print(f"\nERROR: {error}")
        sys.exit(1)
