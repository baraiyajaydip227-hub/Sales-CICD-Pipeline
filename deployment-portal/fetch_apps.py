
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

            # IMPORTANT:
            # item["id"] = Qlik Item ID
            # item["resourceId"] = Actual Qlik App ID

            actual_app_id = item.get("resourceId")
            app_name = item.get("name")

            if not actual_app_id or not app_name:

                print(
                    "WARNING: Skipping application because "
                    "resourceId or name is missing: "
                    f"{app_name}"
                )

                continue

            app = {
                "id": actual_app_id,
                "name": app_name,
                "spaceId": space_id,
                "spaceName": space_name
            }

            applications.append(app)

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

    applications.sort(
        key=lambda x: x["name"].lower()
    )

    print(
        f"{space_name}: {len(applications)} "
        "applications found."
    )

    return applications


# ==========================================
# MAIN
# ==========================================

def main():

    if not API_KEY:

        sys.exit(
            "ERROR: QLIK_API_KEY environment variable is missing."
        )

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
