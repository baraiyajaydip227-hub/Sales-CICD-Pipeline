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

# A standalone Qlik Catalog Script is represented by an app resource
# whose usage is DATA_PREPARATION. Support the common workflow input names.
SCRIPT_ID = (
    os.getenv("SCRIPT_ID", "").strip()
    or os.getenv("APP_ID", "").strip()
    or os.getenv("SOURCE_APP_ID", "").strip()
)
APP_NAME = os.getenv("APP_NAME", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()
TARGET_ENV = os.getenv("TARGET_ENV", "").strip().upper()

SCRIPT_USAGE = "DATA_PREPARATION"


# ---------------------------------------------------------
# CONFIGURATION (same structure as QVF deployment)
# ---------------------------------------------------------

def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Config file not found: {CONFIG_PATH}")

    with open(CONFIG_PATH, "r", encoding="utf-8") as file:
        return json.load(file)


def validate_environment():
    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "SCRIPT_ID (or APP_ID)": SCRIPT_ID,
        "APP_NAME": APP_NAME,
        "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
        "TARGET_SPACE_ID": TARGET_SPACE_ID,
        "TARGET_ENV": TARGET_ENV,
    }

    missing = [key for key, value in required.items() if not value]
    if missing:
        raise ValueError("Missing environment variables: " + ", ".join(missing))

    if TARGET_ENV not in {"SBX", "DEV", "UAT", "PROD"}:
        raise ValueError(f"Invalid TARGET_ENV: {TARGET_ENV}")


def validate_deployment_target(config):
    space_ids = config.get("space_ids", {})
    if not isinstance(space_ids, dict):
        raise ValueError("Invalid configuration: space_ids must be an object")

    configured_target = space_ids.get(TARGET_ENV)
    if not configured_target:
        raise ValueError(f"{TARGET_ENV} Space ID is missing in pipeline_config.json")
    if str(configured_target) != TARGET_SPACE_ID:
        raise ValueError(
            f"TARGET_SPACE_ID does not match configured {TARGET_ENV} Space ID"
        )

    configured_source = space_ids.get("SBX") if TARGET_ENV == "DEV" else None
    if TARGET_ENV == "DEV" and configured_source and SOURCE_SPACE_ID != configured_source:
        raise ValueError("DEV deployment source must be the configured SBX Space.")

    if TARGET_ENV == "UAT":
        dev_space_id = space_ids.get("DEV")
        if not dev_space_id or SOURCE_SPACE_ID != str(dev_space_id):
            raise ValueError("UAT deployment source must be the configured DEV Space.")
    elif TARGET_ENV == "PROD":
        dev_space_id = space_ids.get("DEV")
        if not dev_space_id or SOURCE_SPACE_ID != str(dev_space_id):
            raise ValueError("PROD deployment source must be the configured DEV Space.")

    if SOURCE_SPACE_ID == TARGET_SPACE_ID:
        raise ValueError("Source and target spaces cannot be the same.")

    print(f"Source Space ID    : {SOURCE_SPACE_ID}")
    print(f"Target Environment : {TARGET_ENV}")
    print(f"Target Space ID    : {TARGET_SPACE_ID}")

