            "limit": 1000,
            "includeFolders": "false",
        },
    )

    files_list = result.get("data", []) if isinstance(result, dict) else []
    matches = [
        item for item in files_list
        if item.get("name", "").casefold() == file_name.casefold()
        and item.get("folder") is not True
    ]

    if len(matches) > 1:
        stop(
            f"Multiple target files named '{file_name}' were found. "
            "No file was changed."
        )

    return matches[0] if matches else None


def copy_source_to_target(source_id, source_name, target_connection_id, target_file):
    payload = {
        "name": source_name,
        "sourceId": source_id,
        "connectionId": target_connection_id,
    }

    # Qlik Data Files API copies the source file into the target DataFiles
    # connection. PUT replaces an existing target file; POST creates a new one.
    multipart = {
        "Json": (
            None,
            json.dumps(payload),
            "application/json",
        )
    }

    if target_file:
        target_id = target_file.get("id")
        if not target_id:
            stop("The existing target file did not contain an ID.")

        result = api_request(
            "PUT",
            f"/api/v1/data-files/{target_id}",
            files=multipart,
        )
        action = "REPLACED"
    else:
        result = api_request(
            "POST",
            "/api/v1/data-files",
            files=multipart,
        )
        action = "CREATED"

    return action, result


def main():
    config = load_config()
    source_env, target_env = validate_inputs(config)

    print("=" * 58)
    print("QLIK QVS DEPLOYMENT")
    print("=" * 58)
    print(f"Source environment : {source_env}")
    print(f"Target environment : {target_env}")
    print(f"Source space ID   : {SOURCE_SPACE_ID}")
    print(f"Target space ID   : {TARGET_SPACE_ID}")
    print(f"Selected QVS ID   : {APP_ID}")

    source = get_source_file()
    source_name = source.get("name") or source.get("baseName")
    print(f"Source QVS file   : {source_name}")

    target_connection_id = get_datafile_connection(TARGET_SPACE_ID)
    existing_target = find_target_file(target_connection_id, source_name)

    if existing_target:
        print(
            "Existing target file found. It will be replaced; "
            "the source file will remain unchanged."
        )
    else:
        print("No matching target file found. A new target file will be created.")

    action, result = copy_source_to_target(
        source_id=APP_ID,
        source_name=source_name,
        target_connection_id=target_connection_id,
        target_file=existing_target,
    )

    print("-" * 58)
    print(f"QVS {action} successfully.")
    print(f"File name : {result.get('name', source_name)}")
    print(f"Target ID : {result.get('id', 'not returned')}")
    print(f"Target env: {target_env}")
    print("Source QVS file was not deleted, renamed or modified.")
    print("=" * 58)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop("Deployment cancelled by user.")
