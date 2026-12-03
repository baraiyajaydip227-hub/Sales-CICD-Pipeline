
import json
import os
import sys
import urllib.request
import urllib.error
from urllib.parse import urlencode, urlparse, urljoin, quote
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
            body = response.read().decode("utf-8")

            if not body:
                return {}

            return json.loads(body)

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

    print(f"\nFetching Qlik catalog items from {space_name}...")

    params = urlencode({
        "resourceType": "app",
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
        f"{space_name}: {len(all_items)} catalog items found."
    )

    return all_items


# ==========================================
# GET APP / SCRIPT USAGE
# ==========================================

def get_resource_details(resource_id):

    encoded_id = quote(resource_id, safe="")

    url = f"{TENANT_URL}/api/v1/apps/{encoded_id}"

    result = api_request(url)

    attributes = result.get("attributes") or {}

    return {
        "usage": (
            attributes.get("usage")
            or result.get("usage")
            or ""
        ),
        "name": (
            attributes.get("name")
            or result.get("name")
            or ""
        ),
        "spaceId": (
            attributes.get("spaceId")
            or result.get("spaceId")
            or ""
        )
    }


# ==========================================
# CLASSIFY APPS AND SCRIPTS
# ==========================================

def classify_resources(items, space_name, space_id):

    applications = []
    scripts = []

    print(
        f"\nIdentifying App (QVF) and Script (QVS) "
        f"resources in {space_name}..."
    )

    for item in items:

        resource_id = item.get("resourceId")
        item_id = item.get("id")
        item_name = item.get("name") or ""

        attributes = item.get("resourceAttributes") or {}

        if not resource_id:
            print(
                f"WARNING: Resource ID missing for {item_name}. "
                "Skipping."
            )
            continue

        # First check usage from catalog item metadata.
        usage = (
            attributes.get("usage")
            or item.get("usage")
            or ""
        )

        detail_name = ""
        detail_space_id = ""

        # If usage is not available, fetch resource details.
        if not usage:

            print(
                f"Checking resource details: {item_name}"
            )

            details = get_resource_details(resource_id)

            usage = details["usage"]
            detail_name = details["name"]
            detail_space_id = details["spaceId"]

        resource_name = (
            item_name
            or detail_name
        )

        resource_space_id = (
            item.get("spaceId")
            or attributes.get("spaceId")
            or detail_space_id
        )

        if resource_space_id and resource_space_id != space_id:
            print(
                f"Skipping {resource_name}: "
                "resource belongs to another space."
            )
            continue

        resource = {
            "id": resource_id,
            "itemId": item_id,
            "name": resource_name,
            "spaceId": space_id,
            "spaceName": space_name
        }

        usage = str(usage).upper()

        if usage == "ANALYTICS":

            applications.append(resource)

            print(
                f"APP (QVF): {resource_name} | "
                f"ID: {resource_id}"
            )

        elif usage == "DATA_PREPARATION":

            scripts.append(resource)

            print(
                f"SCRIPT (QVS): {resource_name} | "
                f"ID: {resource_id}"
            )

        else:

            print(
                f"SKIPPED: {resource_name} | "
                f"Usage: {usage or 'NOT FOUND'}"
            )

    applications.sort(
        key=lambda x: x["name"].lower()
    )

    scripts.sort(
        key=lambda x: x["name"].lower()
    )

    return applications, scripts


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

        # STEP 1: Fetch catalog items.
        items = fetch_space_items(
            space_name,
            space_id
        )

        # STEP 2: Classify using Qlik usage metadata.
        applications, scripts = classify_resources(
            items,
            space_name,
            space_id
        )

        # STEP 3: Store both lists.
        all_data["spaces"][space_name] = {
            "spaceId": space_id,
            "applications": applications,
            "scripts": scripts
        }

    # STEP 4: Write apps.json.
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

    # STEP 5: Summary.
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
