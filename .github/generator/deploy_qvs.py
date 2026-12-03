import json
import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "")

APP_ID = (
    os.getenv("APP_ID", "").strip()
    or os.getenv("SOURCE_APP_ID", "").strip()
)
APP_NAME = os.getenv("APP_NAME", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()
TARGET_ENV = os.getenv("TARGET_ENV", "").strip().upper()


# ---------------------------------------------------------
# CONFIGURATION (NO DEPLOYMENT VALIDATION)
# ---------------------------------------------------------

def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Config file not found: {CONFIG_PATH}")

    with open(CONFIG_PATH, "r", encoding="utf-8") as file:
        return json.load(file)


def get_target_environment(config):
    """Use TARGET_ENV when supplied; otherwise infer it from target space ID."""
    if TARGET_ENV:
        return TARGET_ENV

    space_ids = config.get("space_ids", {})
    for environment, space_id in space_ids.items():
        if str(space_id) == TARGET_SPACE_ID:
            return str(environment).upper()

    return ""


# ---------------------------------------------------------
# API HELPERS
# ---------------------------------------------------------

def api_request(
    endpoint,
    method="GET",
    body=None,
    content_type="application/json",
    timeout=180,
):
    url = f"{TENANT_URL}{endpoint}"

    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    if content_type:
        headers["Content-Type"] = content_type

    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response_data = response.read()
            if not response_data:
                return {}

            try:
                return json.loads(response_data.decode("utf-8"))
            except json.JSONDecodeError:
                return response_data

    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
