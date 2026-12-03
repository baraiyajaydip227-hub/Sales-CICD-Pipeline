
import json
import os
import sys
import time
import uuid
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "")

APP_NAME = os.getenv("APP_NAME", "").strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()
TARGET_ENV = os.environ.get("TARGET_ENV", "").strip().upper()
ALLOWED_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}

print("[QVF-DEPLOY] deploy_qvf.py execution started.", flush=True)


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with open(CONFIG_PATH, "r", encoding="utf-8") as file:
        return json.load(file)


def validate_environment():
    target_env = os.environ.get("TARGET_ENV", "").strip().upper()
    target_space_id = os.environ.get("TARGET_SPACE_ID", "").strip()

    if not target_env:
        raise ValueError("TARGET_ENV is required.")

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise ValueError(
            f"Invalid TARGET_ENV: {target_env}. "
            "Allowed values: SBX, DEV, UAT, PROD."
        )

    if not target_space_id:
        raise ValueError("TARGET_SPACE_ID is required.")

    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "APP_NAME": APP_NAME,
        "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
    }

    missing = [
        key for key, value in required.items()
        if not value
    ]

    if missing:
        raise ValueError(
            "Missing environment variables: "
            + ", ".join(missing)
        )


def validate_deployment_target(config):
    space_ids = config.get("space_ids", {})

    if not isinstance(space_ids, dict):
        raise ValueError(
            "Invalid configuration: space_ids must be an object"
        )

    target_env = os.environ.get("TARGET_ENV", "").strip().upper()
    target_space_id = os.environ.get("TARGET_SPACE_ID", "").strip()

    if not target_env:
        raise ValueError("TARGET_ENV is required.")

    if target_env not in ALLOWED_ENVIRONMENTS:
        raise ValueError(f"Invalid TARGET_ENV: {target_env}")

    if not target_space_id:
        raise ValueError("TARGET_SPACE_ID is required.")
