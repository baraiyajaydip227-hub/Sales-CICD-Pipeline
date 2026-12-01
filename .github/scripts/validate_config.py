
import json
import sys
from pathlib import Path

CONFIG_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "pipeline_config.json"
)


def validate_config():

    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        config = json.load(file)

    # Required sections
    required_sections = [
        "project",
        "source",
        "environments",
        "space_ids",
        "deployment"
    ]

    for section in required_sections:
        if section not in config:
            raise ValueError(
                f"Missing configuration section: {section}"
            )

    # Project validation
    project = config["project"]

    for field in ["name", "base_app"]:
        if not project.get(field):
            raise ValueError(
                f"Missing project configuration: {field}"
            )

    # Source validation
    source = config["source"]

    required_source_fields = [
        "qvd_name",
        "bi_view_path",
        "erd_file"
    ]

    for field in required_source_fields:
        if not source.get(field):
            raise ValueError(
                f"Missing source configuration: {field}"
            )

    # Environment validation
    environments = config["environments"]

    if not isinstance(environments, list) or not environments:
        raise ValueError(
            "No deployment environments configured"
        )

    required_environments = ["SBX", "DEV", "UAT", "PROD"]

    for environment in required_environments:
        if environment not in environments:
            raise ValueError(
                f"Missing deployment environment: {environment}"
            )

    # Space ID validation
    space_ids = config["space_ids"]

    for environment in environments:
        if not space_ids.get(environment):
            raise ValueError(
                f"Missing Space ID for environment: {environment}"
            )

    if len(set(space_ids[env] for env in environments)) != len(environments):
        raise ValueError(
            "Duplicate Space IDs found in deployment environments"
        )

    # Deployment validation
    deployment = config["deployment"]

    if deployment.get("artifact_type") != "QVF":
        raise ValueError(
            "Deployment artifact_type must be QVF"
        )

    if deployment.get("no_data") is not True:
        raise ValueError(
            "No-data QVF export must be enabled"
        )

    if deployment.get("promote_same_artifact") is not True:
        raise ValueError(
            "Same-artifact promotion must be enabled"
        )

    if deployment.get("uat_approval_required") is not True:
        raise ValueError(
            "UAT approval must be enabled"
        )

    if deployment.get("prod_manual_approval") is not True:
        raise ValueError(
            "PROD manual approval must be enabled"
        )

    print("Configuration validation successful!")
    print(f"Project: {project['name']}")
    print(f"Base App: {project['base_app']}")
    print(f"QVD: {source['qvd_name']}")
    print(f"Environments: {' -> '.join(environments)}")

    for environment in environments:
        print(
            f"{environment} Space ID: {space_ids[environment]}"
        )

    print("Deployment settings validation successful!")


if __name__ == "__main__":
    try:
        validate_config()
    except Exception as error:
        print(f"Validation failed: {error}")
        sys.exit(1)
