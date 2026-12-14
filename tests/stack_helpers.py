import re
from pathlib import Path

import yaml

# Global constants for tests
ROOT = Path(__file__).resolve().parents[1]
STACKS = ROOT / "stacks"
GATUS_CONFIG = STACKS / "gatus" / "config" / "config.yaml"
NON_HTTP_STACKS = {"1password"}


# Regular expressions for Traefik router rules
HOST_MATCHER = re.compile(r"Host\s*\(([^)]*)\)")
ENV_REFERENCE = re.compile(
    r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))"
)
TEMPLATE_ENV_REFERENCE = re.compile(
    r'\{\{\s*env\s+"([A-Za-z_][A-Za-z0-9_]*)"\s*\}\}'
)
DUMMY_SECRET_REPLACEMENTS = (
    (r"(?:\{\{)?op://docker/home_address/url/url(?:\}\})?", "example.com"),
    (r"(?:\{\{)?op://docker/TrueNas/config/services_ip(?:\}\})?", "10.0.0.0"),
    (r"(?:\{\{)?op://docker/[a-zA-Z0-9/\-]*(?:\}\})?", "DUMMY_SECRET"),
)
DEFAULT_ENVIRONMENT_REPLACEMENTS = {
    "TLD": "example.com",
    "MAIL_TLD": "mail.example.com",
}


def get_traefik_routers(compose_file):
    routers = []
    compose_text = replace_dummy_secrets(
        compose_file.read_text(encoding="utf-8")
    )
    compose = yaml.safe_load(compose_text) or {}

    for service in compose.get("services", {}).values():
        labels = service.get("labels", {}) if isinstance(service, dict) else {}
        if isinstance(labels, list):
            labels = {
                key: value
                for label in labels
                if isinstance(label, str) and "=" in label
                for key, value in [label.split("=", 1)]
            }
        if not isinstance(labels, dict):
            continue

        for label, rule in labels.items():
            if not isinstance(label, str) or not label.startswith(
                "traefik.http.routers."
            ) or not label.endswith(".rule"):
                continue

            router_name = label.removeprefix(
                "traefik.http.routers."
            ).removesuffix(".rule")
            hosts = {
                host.lower()
                for host_rule in HOST_MATCHER.findall(str(rule))
                for host in re.findall(r"`([^`]+)`", host_rule)
            }
            routers.append((router_name.lower(), hosts))

    return routers


def replace_dummy_secrets(contents):
    for pattern, replacement in DUMMY_SECRET_REPLACEMENTS:
        contents = re.sub(pattern, replacement, contents)
    return contents


def get_environment_references(value):
    if isinstance(value, dict):
        references = set()
        for key, item in value.items():
            references.update(get_environment_references(key))
            references.update(get_environment_references(item))
        return references
    if isinstance(value, list):
        references = set()
        for item in value:
            references.update(get_environment_references(item))
        return references
    if not isinstance(value, str):
        return set()

    shell_references = {
        brace_name or plain_name
        for brace_name, plain_name in ENV_REFERENCE.findall(value)
    }
    return shell_references | set(TEMPLATE_ENV_REFERENCE.findall(value))


def substitute_environment_variables(contents, replacements=None, unknown="DUMMY"):
    replacements = {
        **DEFAULT_ENVIRONMENT_REPLACEMENTS,
        **(replacements or {}),
    }
    replacements = {key.upper(): value for key, value in replacements.items()}

    def replace_template(match):
        name = match.group(1).upper()
        return str(replacements.get(name, unknown))

    def replace_shell(match):
        name = (match.group(1) or match.group(2)).upper()
        return str(replacements.get(name, unknown))

    contents = TEMPLATE_ENV_REFERENCE.sub(replace_template, contents)
    return ENV_REFERENCE.sub(replace_shell, contents)


def inject_dummy_secrets(test_root):
    for path in test_root.rglob("*"):
        if ".git" in path.parts or not path.is_file():
            continue
        if path.suffix not in {".yaml", ".yml", ".env"}:
            continue

        with path.open(encoding="utf-8", newline="") as source:
            contents = source.read().replace("\r\n", "\n")
        contents = replace_dummy_secrets(contents)
        with path.open("w", encoding="utf-8", newline="") as destination:
            destination.write(contents)


if __name__ == "__main__":
    inject_dummy_secrets(ROOT)
