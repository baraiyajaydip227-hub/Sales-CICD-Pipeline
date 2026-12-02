
import json
import os
import sys
import urllib.request
import urllib.error
from urllib.parse import urlencode, urlparse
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

    if parsed.scheme != "https" or parsed.hostname != urlparse(TENANT_URL).hostname:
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
            return json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as error:
        message = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Qlik API HTTP {error.code}: {message}"
        ) from error

    except urllib.error.URLError as error:
        raise RuntimeError(
            f"Qlik API connection failed: {error.reason}"
        ) from error


# ==========================================
# FETCH ALL APPS FROM SPACE
# ==========================================

def fetch_space_apps(space_name, space_id):

    print(f"Fetching applications from {space_name}...")

    params = urlencode({
        "resourceType": "app",
        "spaceId": space_id,
        "limit": 100,
        "noActions": "true"
    })

    next_url = f"{TENANT_URL}/api/v1/items?{params}"

    applications = []

    while next_url:

        result = api_request(next_url)

        items = result.get("data", [])

        for item in items:

            app = {
                "id": item.get("id"),
                "name": item.get("name"),
                "spaceId": space_id,
                "spaceName": space_name
            }

            if app["id"] and app["name"]:
                applications.append(app)

        next_link = result.get("links", {}).get("next")

        next_url = (
            next_link.get("href")
            if next_link and next_link.get("href")
            else None
        )

    applications.sort(
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(applications)} applications found."
    )

    return applications


# ==========================================
# MAIN
# ==========================================

def main():

    if not API_KEY:
        sys.exit("ERROR: QLIK_API_KEY environment variable is missing.")

    all_apps = {
        "tenant": TENANT_URL,
        "spaces": {}
    }

    for space_name, space_id in SPACES.items():

        apps = fetch_space_apps(
            space_name,
            space_id
        )

        all_apps["spaces"][space_name] = {
            "spaceId": space_id,
            "applications": apps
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
            all_apps,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("--------------------------------")
    print("Qlik applications export completed.")
    print(f"Output: {OUTPUT_FILE}")
    print("--------------------------------")


if __name__ == "__main__":
    main()
