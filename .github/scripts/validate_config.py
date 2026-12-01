
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / ".github" / "config" / "pipeline_config.json"


def load_config():

    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Config file not found: {CONFIG_PATH}"
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def validate_config():

    config = load_config()

    # 1. Required sections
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

    # 2. Project validation
    project = config["project"]

    for field in ["name", "base_app"]:
        if not project.get(field):
            raise ValueError(
                f"Missing project configuration: {field}"
            )

    # 3. Source validation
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

    # 4. Environment validation
    environments = config["environments"]

    if not isinstance(environments, list) or not environments:
        raise ValueError(
            "No deployment environments configured"
        )

    required_environments = [
        "SBX",
        "DEV",
        "UAT",
        "PROD"
    ]

    for environment in required_environments:
        if environment not in environments:
            raise ValueError(
                f"Missing deployment environment: {environment}"
            )

    if len(environments) != len(set(environments)):
        raise ValueError(
            "Duplicate environments found in configuration"
        )

    # 5. Space ID validation
    space_ids = config["space_ids"]

    if not isinstance(space_ids, dict):
        raise ValueError(
            "space_ids must be a JSON object"
        )

    for environment in environments:
        space_id = space_ids.get(environment)

        if not isinstance(space_id, str) or not space_id.strip():
            raise ValueError(
                f"Missing or invalid Space ID for {environment}"
            )

    configured_space_ids = [
        space_ids[environment]
        for environment in environments
    ]

    if len(configured_space_ids) != len(set(configured_space_ids)):
        raise ValueError(
            "Duplicate Space IDs found in deployment environments"
        )

    # 6. Deployment validation
    deployment = config["deployment"]

    if deployment.get("artifact_type") != "QVF":
        raise ValueError(
            "Deployment artifact_type must be QVF"
        )

    required_flags = [
        "no_data",
        "promote_same_artifact",
        "uat_approval_required",
        "prod_manual_approval"
    ]

    for flag in required_flags:
        if deployment.get(flag) is not True:
            raise ValueError(
                f"Deployment setting must be true: {flag}"
            )

    # 7. Final validation summary
    print("====================================")
    print("CONFIGURATION VALIDATION SUCCESSFUL")
    print("====================================")

    print(f"Project      : {project['name']}")
    print(f"Base App     : {project['base_app']}")
    print(f"QVD          : {source['qvd_name']}")
    print(
        f"Environments : {' -> '.join(environments)}"
    )

    print("\nConfigured Deployment Spaces:")

    for environment in environments:
        print(
            f"{environment}: {space_ids[environment]}"
        )

    print("\nDeployment Settings:")
    print(f"Artifact Type       : {deployment['artifact_type']}")
    print(f"No Data             : {deployment['no_data']}")
    print(
        f"Same Artifact       : {deployment['promote_same_artifact']}"
    )
    print(
        f"UAT Approval        : {deployment['uat_approval_required']}"
    )
    print(
        f"PROD Manual Approval: {deployment['prod_manual_approval']}"
    )

    print("\nAll configuration checks passed!")


if __name__ == "__main__":

    try:
        validate_config()

    except Exception as error:
        print(f"\nConfiguration validation failed: {error}")
        sys.exit(1)
