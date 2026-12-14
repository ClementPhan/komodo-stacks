import re
import tomllib
import unittest

import yaml

from tests.stack_helpers import ROOT, STACKS, replace_dummy_secrets

SYNCS = ROOT / "syncs"
EXPECTED_REPO = "ClementPhan/komodo-stacks"
ENV_ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
ENVIRONMENT_ENTRY = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)(?:\s*=.*)?$"
)
ENV_REFERENCE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
TEMPLATE_ENV_REFERENCE = re.compile(
    r'\{\{\s*env\s+"([A-Za-z_][A-Za-z0-9_]*)"\s*\}\}'
)
BUILTIN_ENVIRONMENT_VARIABLES = {"PWD"}


def get_sync_entries(sync_file):
    sync = tomllib.loads(sync_file.read_text(encoding="utf-8"))
    sync_entries = sync.get("stack", [])
    return sync_entries if isinstance(sync_entries, list) else [sync_entries]


def get_declared_environment_variables(stack_dir, sync_entries):
    variables = set(BUILTIN_ENVIRONMENT_VARIABLES)
    env_files = set(stack_dir.glob("*.env"))
    env_files.add(stack_dir / ".env")

    for env_file in env_files:
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#"):
                continue
            match = ENV_ASSIGNMENT.match(line)
            if match:
                variables.add(match.group(1))

    for entry in sync_entries:
        environment = entry.get("config", {}).get("environment", "")
        for line in environment.splitlines():
            match = ENV_ASSIGNMENT.match(line)
            if match:
                variables.add(match.group(1))

    return variables


def get_compose_environment_variables(compose_services, service_names):
    variables = set()
    for service_name in service_names:
        environment = compose_services.get(service_name, {}).get("environment", {})
        if isinstance(environment, dict):
            variables.update(
                name for name in environment if isinstance(name, str)
            )
        elif isinstance(environment, list):
            for entry in environment:
                if isinstance(entry, str):
                    match = ENVIRONMENT_ENTRY.match(entry)
                    if match:
                        variables.add(match.group(1))

    return variables


def get_yaml_references(value):
    references = set()
    if isinstance(value, dict):
        for key, item in value.items():
            references.update(get_yaml_references(key))
            references.update(get_yaml_references(item))
    elif isinstance(value, list):
        for item in value:
            references.update(get_yaml_references(item))
    elif isinstance(value, str):
        references.update(ENV_REFERENCE.findall(value))
    return references


class StackSyncTests(unittest.TestCase):
    def test_every_stack_has_a_sync(self):
        missing_syncs = [
            compose_file.parent.name
            for compose_file in STACKS.glob("**/compose.yaml")
            if not (SYNCS / f"{compose_file.parent.name}.toml").is_file()
        ]
        self.assertEqual(
            [],
            sorted(missing_syncs),
            "Stacks missing sync files: " + ", ".join(sorted(missing_syncs)),
        )

    def test_sync_branch_is_main_or_undefined(self):
        invalid_branches = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            branches = [
                entry.get("config", {}).get("branch")
                for entry in get_sync_entries(sync_file)
            ]
            invalid = [branch for branch in branches if branch not in (None, "main")]
            if invalid:
                invalid_branches[stack_name] = invalid

        self.assertEqual(
            {},
            invalid_branches,
            "Stack sync branches must be omitted or set to 'main'",
        )

    def test_sync_repo_matches_repository(self):
        invalid_repos = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            for entry in get_sync_entries(sync_file):
                repo = entry.get("config", {}).get("repo")
                if repo != EXPECTED_REPO:
                    invalid_repos.setdefault(stack_name, []).append(repo)

        self.assertEqual(
            {},
            invalid_repos,
            f"Stack sync repos must be '{EXPECTED_REPO}'",
        )

    def test_sync_run_directory_matches_stack(self):
        invalid_run_directories = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            for entry in get_sync_entries(sync_file):
                run_directory = entry.get("config", {}).get("run_directory")
                expected_directory = f"stacks/{stack_name}"
                if run_directory != expected_directory:
                    invalid_run_directories.setdefault(stack_name, []).append(
                        run_directory
                    )

        self.assertEqual(
            {},
            invalid_run_directories,
            "Stack sync run_directories must exactly match stacks/<stack> without './'",
        )

    def test_sync_files_exist_in_stack_folder(self):
        missing_files = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_dir = compose_file.parent
            stack_name = stack_dir.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            for entry in get_sync_entries(sync_file):
                config = entry.get("config", {})
                declared_paths = [
                    file_config.get("path")
                    for field in ("config_files", "additional_env_files")
                    for file_config in config.get(field, [])
                ]

                for declared_path in declared_paths:
                    if declared_path and not (stack_dir / declared_path).is_file():
                        missing_files.setdefault(stack_name, []).append(declared_path)

        self.assertEqual(
            {},
            missing_files,
            "Files declared in stack syncs must exist in their stack folders",
        )

    def test_config_files_declare_existing_services(self):
        invalid_services = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            compose_text = replace_dummy_secrets(
                compose_file.read_text(encoding="utf-8")
            )
            compose = yaml.safe_load(compose_text) or {}
            compose_services = compose.get("services", {})
            for entry in get_sync_entries(sync_file):
                config_files = entry.get("config", {}).get("config_files", [])
                for config_file in config_files:
                    path = config_file.get("path", "<unknown file>")
                    services = config_file.get("services")
                    if (services is None or services == []) and len(
                        compose_services
                    ) == 1:
                        services = list(compose_services)

                    if not isinstance(services, list) or not services:
                        invalid_services.setdefault(stack_name, []).append(
                            f"{path}: missing non-empty services list"
                        )
                        continue

                    unknown_services = [
                        service
                        for service in services
                        if not isinstance(service, str)
                        or service not in compose_services
                    ]
                    if unknown_services:
                        invalid_services.setdefault(stack_name, []).append(
                            f"{path}: unknown services {unknown_services}"
                        )

        self.assertEqual(
            {},
            invalid_services,
            "Each sync config_file must declare services present in its stack",
        )

    def test_every_stack_file_is_declared_in_sync(self):
        undeclared_files = {}
        for stack_dir in (path for path in STACKS.iterdir() if path.is_dir()):
            stack_name = stack_dir.name
            sync_file = SYNCS / f"{stack_name}.toml"
            declared_paths = set()
            if sync_file.is_file():
                for entry in get_sync_entries(sync_file):
                    config = entry.get("config", {})
                    declared_paths.update(
                        file_config.get("path")
                        for field in ("config_files", "additional_env_files")
                        for file_config in config.get(field, [])
                        if file_config.get("path")
                    )

            stack_files = {
                path.relative_to(stack_dir).as_posix()
                for path in stack_dir.rglob("*")
                if path.is_file()
                and path.name not in {"compose.yaml", "compose.yml", ".env"}
            }
            undeclared = sorted(stack_files - declared_paths)
            if undeclared:
                undeclared_files[stack_name] = undeclared

        self.assertEqual(
            {},
            undeclared_files,
            "Stack files must be declared in sync config_files or additional_env_files",
        )

    def test_compose_environment_variables_are_defined_in_stack_or_sync(self):
        undefined_variables = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            sync_entries = get_sync_entries(sync_file) if sync_file.is_file() else []
            declared_variables = get_declared_environment_variables(
                compose_file.parent, sync_entries
            )
            compose_text = replace_dummy_secrets(
                compose_file.read_text(encoding="utf-8")
            )
            compose = yaml.safe_load(compose_text) or {}
            referenced_variables = get_yaml_references(compose)

            undefined = sorted(referenced_variables - declared_variables)
            if undefined:
                undefined_variables[stack_name] = undefined

        self.assertEqual(
            {},
            undefined_variables,
            "Compose variables must be defined in stack env files or sync environment",
        )

    def test_stack_config_environment_variables_are_defined_in_compose(self):
        undefined_variables = {}
        for compose_file in STACKS.glob("**/compose.yaml"):
            stack_name = compose_file.parent.name
            sync_file = SYNCS / f"{stack_name}.toml"
            if not sync_file.is_file():
                continue

            compose_text = replace_dummy_secrets(
                compose_file.read_text(encoding="utf-8")
            )
            compose = yaml.safe_load(compose_text) or {}
            compose_services = compose.get("services", {})

            for entry in get_sync_entries(sync_file):
                for config_file in entry.get("config", {}).get("config_files", []):
                    path = config_file.get("path")
                    if not path:
                        continue
                    config_path = compose_file.parent / path
                    if not config_path.is_file():
                        continue

                    service_names = config_file.get("services")
                    if not service_names and len(compose_services) == 1:
                        service_names = list(compose_services)
                    if not service_names:
                        continue

                    declared_variables = get_compose_environment_variables(
                        compose_services, service_names
                    )
                    referenced_variables = set()
                    config_text = replace_dummy_secrets(
                        config_path.read_text(encoding="utf-8")
                    )
                    if config_path.suffix.lower() in {".yaml", ".yml"}:
                        config_text = re.sub(
                            r'\{\{\s*env\s+"([A-Za-z_][A-Za-z0-9_]*)"\s*\}\}',
                            r"${\1}",
                            config_text,
                        )
                        config = yaml.safe_load(config_text) or {}
                        referenced_variables.update(get_yaml_references(config))
                    else:
                        for line in config_text.splitlines():
                            if line.lstrip().startswith("#"):
                                continue
                            referenced_variables.update(
                                ENV_REFERENCE.findall(line)
                            )
                            referenced_variables.update(
                                TEMPLATE_ENV_REFERENCE.findall(line)
                            )

                    undefined = sorted(referenced_variables - declared_variables)
                    if undefined:
                        undefined_variables.setdefault(stack_name, []).append(
                            f"{path}: {undefined}"
                        )

        self.assertEqual(
            {},
            undefined_variables,
            "Stack config files must use variables defined in their Compose services",
        )


if __name__ == "__main__":
    unittest.main()
