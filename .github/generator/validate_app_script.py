
import json
import os
import sys
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

CONFIG_PATH = (
    ROOT
    / ".github"
    / "config"
    / "script_validation.json"
)

TENANT_URL = os.getenv(
    "QLIK_TENANT_URL", ""
).rstrip("/")

ACCESS_TOKEN = os.getenv(
    "QLIK_ACCESS_TOKEN", ""
)

APP_ID = os.getenv(
    "QLIK_APP_ID", ""
).strip()

APP_NAME = os.getenv(
    "APP_NAME", "Selected Qlik App"
).strip()


# ---------------------------------------------------------
# LOAD VALIDATION CONFIGURATION
# ---------------------------------------------------------

def load_validation_config():

    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Validation config not found: {CONFIG_PATH}"
        )

    with open(
        CONFIG_PATH,
        "r",
        encoding="utf-8"
    ) as file:

        config = json.load(file)

    blocked_paths = config.get("blocked_paths", [])

    if not isinstance(blocked_paths, list):
        raise ValueError(
            "blocked_paths must be a JSON array."
        )

    for index, rule in enumerate(blocked_paths):

        if not isinstance(rule, dict):
            raise ValueError(
                f"Invalid validation rule at index {index}."
            )

        if not rule.get("pattern"):
            raise ValueError(
                f"Missing pattern in validation rule {index}."
            )

        if not rule.get("reason"):
            raise ValueError(
                f"Missing reason in validation rule {index}."
            )

    return blocked_paths


# ---------------------------------------------------------
# VALIDATE ENVIRONMENT
# ---------------------------------------------------------

def validate_environment():

    required = {
        "QLIK_TENANT_URL": TENANT_URL,
        "QLIK_ACCESS_TOKEN": ACCESS_TOKEN,
        "QLIK_APP_ID": APP_ID
    }

    missing = [
        key
        for key, value in required.items()
        if not value
    ]

    if missing:
        raise ValueError(
            "Missing environment variables: "
            + ", ".join(missing)
        )


# ---------------------------------------------------------
# FETCH CURRENT QLIK LOAD SCRIPT
# ---------------------------------------------------------

def get_current_app_script():

    encoded_app_id = urllib.parse.quote(
        APP_ID,
        safe=""
    )

    endpoint = (
        f"{TENANT_URL}/api/v1/apps/"
        f"{encoded_app_id}/scripts/current"
    )

    request = urllib.request.Request(
        endpoint,
        headers={
            "Authorization": f"Bearer {ACCESS_TOKEN}",
            "Accept": "application/json"
        },
        method="GET"
    )

    print("Fetching current Qlik application script...")

    try:

        with urllib.request.urlopen(
            request,
            timeout=180
        ) as response:

            response_data = response.read()

            if not response_data:
                raise RuntimeError(
                    "Qlik API returned an empty script response."
                )

            result = json.loads(
                response_data.decode("utf-8")
            )

    except urllib.error.HTTPError as error:

        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise RuntimeError(
            f"Unable to fetch Qlik Load Script.\n"
            f"HTTP Status: {error.code}\n"
            f"Response: {error_body}"
        ) from error

    except urllib.error.URLError as error:

        raise RuntimeError(
            f"Qlik API connection failed: {error}"
        ) from error

    script = result.get("script")

    if not isinstance(script, str):
        raise RuntimeError(
            "Qlik API response does not contain a valid script."
        )

    if not script.strip():
        raise RuntimeError(
            "Selected Qlik application has an empty Load Script. "
            "Validation cannot continue."
        )

    print(
        f"Script fetched successfully: {len(script)} characters."
    )

    return script


# ---------------------------------------------------------
# CHECK BLOCKED PATHS
# ---------------------------------------------------------

def validate_script(script, rules):

    failures = []

    script_lines = script.splitlines()

    for rule in rules:

        pattern = rule["pattern"]
        reason = rule["reason"]

        for line_number, line in enumerate(
            script_lines,
            start=1
        ):

            if pattern.casefold() in line.casefold():

                failures.append({
                    "pattern": pattern,
                    "reason": reason,
                    "line_number": line_number,
                    "line": line.strip()
                })

    return failures


# ---------------------------------------------------------
# DISPLAY VALIDATION RESULT
# ---------------------------------------------------------

def display_failures(failures):

    print("\n" + "=" * 55)
    print("QLIK SCRIPT VALIDATION FAILED")
    print("=" * 55)

    print(
        f"\nApplication: {APP_NAME}"
    )

    print(
        f"App ID: {APP_ID}"
    )

    print(
        f"\nTotal Issues Found: {len(failures)}"
    )

    for index, failure in enumerate(
        failures,
        start=1
    ):

        print("\n---------------------------------------")

        print(f"Issue: {index}")

        print(
            f"Blocked Path: {failure['pattern']}"
        )

        print(
            f"Reason: {failure['reason']}"
        )

        print(
            f"Line Number: {failure['line_number']}"
        )

        print(
            f"Script Line: {failure['line']}"
        )

    print("\n---------------------------------------")

    print(
        "ACTION REQUIRED: Update the Qlik Load Script "
        "and run deployment again."
    )

    print(
        "QVF Build and Deployment have been blocked."
    )

    print("=" * 55)


# ---------------------------------------------------------
# MAIN VALIDATION
# ---------------------------------------------------------

def main():

    print("\n========== QLIK SCRIPT VALIDATION ==========")

    print(f"Application: {APP_NAME}")
    print(f"App ID: {APP_ID}")

    validate_environment()

    rules = load_validation_config()

    if not rules:

        print(
            "No blocked paths configured. Validation passed."
        )

        return

    script = get_current_app_script()

    failures = validate_script(
        script,
        rules
    )

    if failures:

        display_failures(failures)

        sys.exit(1)

    print("\n" + "=" * 55)

    print(
        "QLIK SCRIPT VALIDATION PASSED"
    )

    print(
        f"Application: {APP_NAME}"
    )

    print(
        f"Rules Checked: {len(rules)}"
    )

    print(
        "No restricted paths found."
    )

    print(
        "QVF Build and Deployment can continue."
    )

    print("=" * 55)


# ---------------------------------------------------------
# EXECUTION
# ---------------------------------------------------------

if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print("\nSCRIPT VALIDATION ERROR")

        print(str(error))

        sys.exit(1)
