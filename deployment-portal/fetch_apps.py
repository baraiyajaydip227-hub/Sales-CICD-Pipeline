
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
# FETCH RESOURCES FROM SPACE
# ==========================================

def fetch_space_resources(space_name, space_id, resource_type):

    print(
        f"\nFetching {resource_type.upper()} resources "
        f"from {space_name}..."
    )

    params = urlencode({
        "resourceType": resource_type,
        "spaceId": space_id,
        "limit": 100,
        "noActions": "true"
    })

    next_url = f"{TENANT_URL}/api/v1/items?{params}"

    resources = []
    visited_urls = set()

    while next_url:

        if next_url in visited_urls:
            raise RuntimeError(
                "Duplicate pagination URL detected."
            )

        visited_urls.add(next_url)

        result = api_request(next_url)

        items = result.get("data", [])

        if not isinstance(items, list):
            raise RuntimeError(
                "Unexpected Qlik Items API response."
            )

        for item in items:

            actual_resource_id = item.get("resourceId")
            item_id = item.get("id")
            resource_name = item.get("name")

            item_space_id = item.get("spaceId")

            if item_space_id != space_id:
                continue

            if not resource_name:
                print(
                    f"WARNING: Skipping item without name: {item_id}"
                )
                continue

            if not actual_resource_id:
                print(
                    f"WARNING: Skipping {resource_name}; "
                    "resourceId is missing."
                )
                continue

            resource = {
                "id": actual_resource_id,
                "itemId": item_id,
                "name": resource_name,
                "spaceId": space_id,
                "spaceName": space_name
            }

            resources.append(resource)

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        if next_link:
            next_url = urljoin(
                f"{TENANT_URL}/",
                next_link
            )
        else:
            next_url = None

    # Remove duplicate resources by actual resource ID.
    unique_resources = {
        resource["id"]: resource
        for resource in resources
    }

    resources = sorted(
        unique_resources.values(),
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(resources)} "
        f"{resource_type.upper()} resources found."
    )

    for resource in resources:
        print(
            f"{resource_type.upper()}: {resource['name']} | "
            f"Resource ID: {resource['id']} | "
            f"Item ID: {resource['itemId']}"
        )

    return resources


# ==========================================
# FETCH APPS (QVF)
# ==========================================

def fetch_space_apps(space_name, space_id):

    return fetch_space_resources(
        space_name,
        space_id,
        "app"
    )


# ==========================================
# FETCH SCRIPTS (QVS)
# ==========================================

def fetch_space_scripts(space_name, space_id):

    return fetch_space_resources(
        space_name,
        space_id,
        "script"
    )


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

        # Fetch App (QVF)
        applications = fetch_space_apps(
            space_name,
            space_id
        )

        # Fetch standalone Script (QVS)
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
