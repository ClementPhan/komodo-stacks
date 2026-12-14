import re
import unittest
from urllib.parse import urlsplit

import yaml

from tests.stack_helpers import GATUS_CONFIG, ROOT, STACKS, get_traefik_routers

HOST_MATCHER = re.compile(r"Host\s*\(([^)]*)\)")
TRAEFIK_FILE_PROVIDER = ROOT / "stacks" / "traefik" / "config" / "file_provider"

GATUS_TRAEFIK_EXCEPTIONS = {
    "example.com": "domain",
    "mail.example.com": "domain",
    "idrac.example.com": "infrastructure",
    "box.example.com": "infrastructure",
    "gul.example.com": "device",
    "hub.example.com": "device",
    "evcc.example.com": "no-traefik-service",
}


def normalize_host(host):
    host = host.lower()
    host = re.sub(
        r"\{\{\s*env\s+[\"']tld[\"']\s*\}\}",
        "example.com",
        host,
    )
    host = host.replace("${tld}", "example.com")
    host = host.replace("${mail_tld}", "mail.example.com")
    return host


def get_compose_router_hosts():
    router_hosts = set()
    for compose_file in STACKS.glob("**/compose.yaml"):
        for _, hosts in get_traefik_routers(compose_file):
            router_hosts.update(normalize_host(host) for host in hosts)
    return router_hosts


def get_traefik_router_hosts():
    router_hosts = get_compose_router_hosts()
    for provider_file in TRAEFIK_FILE_PROVIDER.glob("*.yaml"):
        for host_rule in HOST_MATCHER.findall(
            provider_file.read_text(encoding="utf-8")
        ):
            for host in re.findall(r"`([^`]+)`", host_rule):
                router_hosts.add(normalize_host(host))

    return router_hosts


def get_gatus_endpoint_hosts():
    config = yaml.safe_load(GATUS_CONFIG.read_text(encoding="utf-8")) or {}
    endpoint_hosts = set()
    for endpoint in config.get("endpoints", []):
        url = endpoint.get("url")
        if not isinstance(url, str):
            continue
        url = url.replace("${TLD}", "example.com")
        url = url.replace("${MAIL_TLD}", "mail.example.com")
        hostname = urlsplit(url).hostname
        if hostname:
            endpoint_hosts.add(hostname.lower())
    return endpoint_hosts


def assert_missing_hosts(test_case, source, missing, message):
    test_case.assertEqual(
        [],
        missing,
        f"{source} - {message}: " + ", ".join(missing),
    )


class UptimeMonitoringTests(unittest.TestCase):
    def test_all_traefik_router_hosts_are_monitored(self):
        router_hosts = get_compose_router_hosts()
        self.assertTrue(router_hosts, "No Traefik Host() router rules were found")

        endpoint_hosts = get_gatus_endpoint_hosts()
        missing_hosts = sorted(router_hosts - endpoint_hosts)
        assert_missing_hosts(
            self,
            "Traefik",
            missing_hosts,
            "Traefik router hosts missing from Gatus endpoints",
        )

    def test_all_gatus_endpoints_have_a_traefik_router(self):
        endpoint_hosts = get_gatus_endpoint_hosts()
        router_hosts = get_traefik_router_hosts()

        unexpected_hosts = sorted(endpoint_hosts - router_hosts)
        exceptions = {
            host: GATUS_TRAEFIK_EXCEPTIONS[host]
            for host in unexpected_hosts
            if host in GATUS_TRAEFIK_EXCEPTIONS
        }
        undisclosed_hosts = sorted(
            set(unexpected_hosts) - set(GATUS_TRAEFIK_EXCEPTIONS)
        )
        stale_exceptions = sorted(set(GATUS_TRAEFIK_EXCEPTIONS) - set(unexpected_hosts))

        exception_report = ", ".join(
            f"{host} [{category}]" for host, category in sorted(exceptions.items())
        )
        stale_report = ", ".join(stale_exceptions)
        mismatch_message = "Gatus endpoints missing a Traefik router"
        if exception_report:
            mismatch_message += "\nKnown exceptions:\n" + exception_report
        assert_missing_hosts(
            self,
            "Gatus",
            undisclosed_hosts,
            mismatch_message,
        )
        self.assertEqual(
            [],
            stale_exceptions,
            "Gatus Traefik exceptions no longer match endpoint/allowlist state: "
            + stale_report,
        )


if __name__ == "__main__":
    unittest.main()
