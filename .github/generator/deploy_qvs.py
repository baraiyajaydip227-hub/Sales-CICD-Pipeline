import json
import os
import sys
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"

TENANT_URL = os.getenv("QLIK_TENANT_URL", "").rstrip("/")
ACCESS_TOKEN = os.getenv("QLIK_ACCESS_TOKEN", "").strip()

APP_ID = os.getenv("APP_ID", "").strip()
APP_NAME = os.getenv("APP_NAME", os.getenv("SCRIPT_NAME", "")).strip()
SOURCE_SPACE_ID = os.getenv("SOURCE_SPACE_ID", "").strip()
TARGET_SPACE_ID = os.getenv("TARGET_SPACE_ID", "").strip()

ALLOWED_SOURCE_ENVIRONMENTS = {"SBX", "DEV"}
ALLOWED_TARGET_ENVIRONMENTS = {"SBX", "DEV", "UAT", "PROD"}
TIMEOUT = 90


def stop(message):
    raise SystemExit(f"ERROR: {message}")


def load_config():
    if not CONFIG_PATH.is_file():
        stop(f"Configuration file not found: {CONFIG_PATH}")

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        stop(f"Unable to read pipeline configuration: {exc}")


def validate_inputs(config):
    missing = [
        name
        for name, value in {
            "QLIK_TENANT_URL": TENANT_URL,
            "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
            "APP_ID": APP_ID,
            "SOURCE_SPACE_ID": SOURCE_SPACE_ID,
            "TARGET_SPACE_ID": TARGET_SPACE_ID,
        }.items()
        if not value
    ]
    if missing:
        stop("Missing required environment variables: " + ", ".join(missing))

    spaces = config.get("space_ids", {})
    source_matches = [
        env for env, space_id in spaces.items()
        if space_id == SOURCE_SPACE_ID
    ]
    target_matches = [
        env for env, space_id in spaces.items()
        if space_id == TARGET_SPACE_ID
    ]

    if len(source_matches) != 1:
        stop("SOURCE_SPACE_ID is not uniquely configured in pipeline_config.json.")
    if len(target_matches) != 1:
        stop("TARGET_SPACE_ID is not uniquely configured in pipeline_config.json.")

    source_env = source_matches[0].upper()
    target_env = target_matches[0].upper()

    if source_env not in ALLOWED_SOURCE_ENVIRONMENTS:
        stop("QVS source must be SBX or DEV.")
    if target_env not in ALLOWED_TARGET_ENVIRONMENTS:
        stop("Target must be SBX, DEV, UAT or PROD.")
    if SOURCE_SPACE_ID == TARGET_SPACE_ID:
        stop("Source and target spaces cannot be the same.")

    return source_env, target_env


def api_request(method, path, *, params=None, files=None):
    url = f"{TENANT_URL}{path}"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Accept": "application/json",
    }

    try:
        response = requests.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            files=files,
