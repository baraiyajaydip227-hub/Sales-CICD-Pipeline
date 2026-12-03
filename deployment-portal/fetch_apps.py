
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
# FETCH ALL ITEMS FROM SPACE
# ==========================================

def fetch_space_items(space_name, space_id):

    print(f"Fetching Qlik items from {space_name}...")

    params = urlencode({
        "spaceId": space_id,
        "limit": 100,
        "noActions": "true"
    })

    next_url = f"{TENANT_URL}/api/v1/items?{params}"

    all_items = []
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

        all_items.extend(items)

        next_link = (
            result.get("links", {})
            .get("next", {})
            .get("href")
        )

        next_url = (
            urljoin(f"{TENANT_URL}/", next_link)
            if next_link else None
        )

    print(
        f"{space_name}: {len(all_items)} total items found."
    )

    return all_items


# ==========================================
# EXTRACT APPS (QVF)
# ==========================================

def extract_apps(items, space_name, space_id):

    applications = []
    apps_by_id = {}

    for item in items:

        if item.get("resourceType") != "app":
            continue

        actual_app_id = item.get("resourceId")
        app_name = item.get("name")

        if not actual_app_id or not app_name:
            print(
                "WARNING: Skipping app because "
                "resourceId or name is missing."
            )
            continue

        app = {
            "id": actual_app_id,
            "name": app_name,
            "spaceId": space_id,
            "spaceName": space_name
        }

        apps_by_id[actual_app_id] = app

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
# EXTRACT SCRIPTS (QVS)
# ==========================================

def extract_scripts(items, space_name, space_id):

    scripts_by_id = {}

    for item in items:

        app_name = (
            item.get("name")
            or ""
        )

        attributes = item.get("resourceAttributes") or {}

        technical_name = (
            attributes.get("name")
            or attributes.get("fileName")
            or attributes.get("technicalName")
            or ""
        )

        # Identify QVS files using their actual extension.
        if not (
            app_name.lower().endswith(".qvs")
            or technical_name.lower().endswith(".qvs")
        ):
            continue

        script_id = (
            item.get("resourceId")
            or item.get("id")
        )

        script_name = (
            app_name
            if app_name.lower().endswith(".qvs")
            else technical_name
        )

        if not script_id or not script_name:
            continue

        script = {
            "id": script_id,
            "itemId": item.get("id"),
            "name": script_name,
            "spaceId": space_id,
            "spaceName": space_name,
            "resourceType": item.get("resourceType", "")
        }

        scripts_by_id[script_id] = script

    scripts = sorted(
        scripts_by_id.values(),
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(scripts)} "
        "QVS scripts found."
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

        # Fetch all items only once per space.
        items = fetch_space_items(
            space_name,
            space_id
        )

        # Extract App (QVF).
        applications = extract_apps(
            items,
            space_name,
            space_id
        )

        # Extract Script (QVS).
        scripts = extract_scripts(
            items,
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
