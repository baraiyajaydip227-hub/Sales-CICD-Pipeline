
import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def api_request(url, token, method="GET"):
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json"
        },
        method=method
    )

    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def check_app_privileges(tenant, token, app_id, source_space_id=None):
    print("\nChecking Qlik Application Permissions...")

    check_url = f"{tenant}/api/v1/apps/{app_id}"

    try:
        app_info = api_request(check_url, token)

        privileges = app_info.get("privileges", [])

        print("App Permission Check:")
        print(f"Available Privileges: {privileges}")
        print(f"Export Permission: {'export' in privileges}")

        # Validate source space when Qlik returns the app's space ID.
        actual_space_id = app_info.get("spaceId")

        if not actual_space_id:
            actual_space_id = (
                app_info.get("attributes", {}).get("spaceId")
            )

        if source_space_id and actual_space_id:
            if actual_space_id != source_space_id:
                raise RuntimeError(
                    "Selected application does not belong "
                    "to the selected Source Space."
                )

            print(f"Source Space Validation: {actual_space_id}")

        return app_info

    except urllib.error.HTTPError as error:
        error_body = error.read().decode(
            "utf-8", errors="replace"
        )

        print(f"App Permission Check Failed: HTTP {error.code}")
        print(f"Qlik API Error: {error_body}")

        raise RuntimeError(
            "Unable to verify Qlik application permissions."
        )


def safe_filename(value):
    cleaned = "".join(
        char if char.isalnum() or char in ("-", "_") else "_"
        for char in value
    )

    cleaned = cleaned.strip("_")

    if not cleaned:
        raise ValueError("Application name is invalid for a filename.")

    return cleaned


def export_qvf():
    config = load_config()

    tenant = os.environ.get(
        "QLIK_TENANT_URL", ""
    ).rstrip("/")

    token = os.environ.get("QLIK_ACCESS_TOKEN")
    app_id = os.environ.get("QLIK_APP_ID")
    app_name = os.environ.get("APP_NAME")

    source_space_id = os.environ.get("SOURCE_SPACE_ID")

    if not tenant or not token:
        raise RuntimeError(
            "Qlik tenant URL or API Key is missing."
        )

    if not app_id:
        raise RuntimeError(
            "Selected Qlik Application ID is missing."
        )

    if not app_name:
        app_name = config["project"]["base_app"]

    if not app_name.strip():
        raise RuntimeError("Application name cannot be empty.")

    if config.get("deployment", {}).get("no_data") is not True:
        raise RuntimeError(
            "No-data export must be enabled in pipeline_config.json."
        )

    print("=" * 55)
    print("Starting Qlik Cloud QVF Export")
    print("=" * 55)

    print(f"Application: {app_name}")
    print(f"Application ID: {app_id}")
    print(f"Source Space ID: {source_space_id or 'Not supplied'}")
    print("No-Data Export: Enabled")

    # STEP 1: Check application permissions and source space
    check_app_privileges(
        tenant,
        token,
        app_id,
        source_space_id
    )

    # STEP 2: Start QVF export
    export_url = (
        f"{tenant}/api/v1/apps/{app_id}/export?NoData=true"
    )

    request = urllib.request.Request(
        export_url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/octet-stream"
        },
        method="POST"
    )

    print("\nStarting export request...")

    try:
        with urllib.request.urlopen(
            request, timeout=120
        ) as response:
            download_url = response.headers.get("Location")

        if not download_url:
            raise RuntimeError(
                "Qlik export Location header is missing."
            )

        if download_url.startswith("/"):
            download_url = tenant + download_url

        parsed_url = urlparse(download_url)

        if parsed_url.scheme != "https":
            raise RuntimeError(
                "Unexpected QVF download URL scheme."
            )

        tenant_host = urlparse(tenant).netloc

        download_headers = {}

        if parsed_url.netloc == tenant_host:
            download_headers["Authorization"] = (
                f"Bearer {token}"
            )

        download_request = urllib.request.Request(
            download_url,
            headers=download_headers
        )

        with urllib.request.urlopen(
            download_request, timeout=300
        ) as response:
            qvf_data = response.read()

        if not qvf_data:
            raise RuntimeError(
                "Exported QVF file is empty."
            )

        # STEP 3: Create versioned QVF artifact
        version = os.environ.get(
            "GITHUB_RUN_NUMBER", "local"
        )

        commit = os.environ.get(
            "GITHUB_SHA", "local"
        )[:7]

        timestamp = datetime.now(
            timezone.utc
        ).strftime("%Y%m%dT%H%M%SZ")

        output_dir = ROOT / "dist"
        output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        filename = (
            f"{safe_filename(app_name)}"
            f"-v{version}-{commit}-{timestamp}.qvf"
        )

        output_path = output_dir / filename
        output_path.write_bytes(qvf_data)

        print("\nQVF export successful.")
        print(f"Artifact: {filename}")
        print(f"Size: {len(qvf_data)} bytes")

        # STEP 4: Write GitHub Actions output
        github_output = os.environ.get("GITHUB_OUTPUT")

        if github_output:
            with open(
                github_output,
                "a",
                encoding="utf-8"
            ) as file:
                file.write(
                    f"qvf_path=dist/{filename}\n"
                )

        print("\nQVF export completed successfully.")

    except urllib.error.HTTPError as error:
        error_body = error.read().decode(
            "utf-8", errors="replace"
        )

        print(f"HTTP Status: {error.code}")
        print(f"Qlik API Error: {error_body}")

        raise RuntimeError(
            f"Qlik export failed. HTTP {error.code}"
        )

    except urllib.error.URLError as error:
        print(f"Connection Error: {error.reason}")

        raise RuntimeError(
            "Unable to connect to Qlik Cloud."
        )


if __name__ == "__main__":
    try:
        export_qvf()

    except Exception as error:
        print(f"\nERROR: {error}")
        sys.exit(1)
