"""Endpoint environment metadata must never mislabel production as testnet."""

import unittest

from scripts.capture_l2_continuous_pipeline import (
    classify_endpoint_environment,
    resolve_capture_endpoint,
)


class CaptureEndpointEnvironmentTests(unittest.TestCase):
    def test_delta_india_production_public_socket(self):
        self.assertEqual(
            classify_endpoint_environment("wss://public-socket.india.delta.exchange"),
            "PRODUCTION",
        )

    def test_delta_india_testnet_public_socket(self):
        self.assertEqual(
            classify_endpoint_environment("wss://socket-ind-pub.testnet.deltaex.org"),
            "SANDBOX / TESTNET",
        )

    def test_unknown_endpoint_fails_closed(self):
        self.assertEqual(
            classify_endpoint_environment("wss://example.invalid"),
            "UNKNOWN",
        )

    def test_lookalike_hostname_is_not_trusted(self):
        self.assertEqual(
            classify_endpoint_environment("wss://public-socket.india.delta.exchange.attacker.invalid"),
            "UNKNOWN",
        )


if __name__ == "__main__":
    unittest.main()


class CaptureEndpointResolutionTests(unittest.TestCase):
    TESTNET = "wss://socket-ind-pub.testnet.deltaex.org"
    PRODUCTION = "wss://public-socket.india.delta.exchange"

    def test_environment_is_explicit_and_defaults_only_by_selection(self):
        self.assertEqual(resolve_capture_endpoint("testnet"), self.TESTNET)
        self.assertEqual(resolve_capture_endpoint("production"), self.PRODUCTION)
        self.assertEqual(resolve_capture_endpoint(" TESTNET "), self.TESTNET)

    def test_matching_root_endpoint_override_is_allowed(self):
        self.assertEqual(resolve_capture_endpoint("production", self.PRODUCTION + "/"), self.PRODUCTION + "/")

    def test_unknown_environment_is_rejected(self):
        for environment in ("", "global", "india", "production-live", None):
            with self.subTest(environment=environment):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint(environment)

    def test_environment_mismatch_is_rejected(self):
        for environment, endpoint in (("production", self.TESTNET), ("testnet", self.PRODUCTION)):
            with self.subTest(environment=environment):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint(environment, endpoint)

    def test_non_tls_or_unapproved_host_is_rejected(self):
        for endpoint in ("ws://public-socket.india.delta.exchange",
                         "https://public-socket.india.delta.exchange",
                         "wss://public-socket.india.delta.exchange.attacker.invalid",
                         "wss://example.invalid"):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint("production", endpoint)

    def test_credentials_nonstandard_ports_and_paths_are_rejected(self):
        for endpoint in ("wss://user:secret@public-socket.india.delta.exchange",
                         "wss://public-socket.india.delta.exchange:8443",
                         "wss://public-socket.india.delta.exchange/private",
                         "wss://public-socket.india.delta.exchange/ob_updates"):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint("production", endpoint)

    def test_query_and_fragment_are_rejected(self):
        for suffix in ("?token=secret", "#fragment"):
            with self.subTest(suffix=suffix):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint("production", self.PRODUCTION + suffix)

    def test_malformed_authorities_and_ports_fail_closed(self):
        malformed_endpoints = (
            "wss://public-socket.india.delta.exchange:not-a-port",
            "wss://public-socket.india.delta.exchange:65536",
            "wss://[2001:db8::1",
            "wss://public-socket.india.delta.exchange:",
        )
        for endpoint in malformed_endpoints:
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    resolve_capture_endpoint("production", endpoint)
