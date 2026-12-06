"""Regression test for deduplicating IPv4 addresses in _darwin_address_map."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from netping import network


class TestDarwinAddressMapDedup(unittest.TestCase):
    def test_darwin_address_map_deduplicates_repeated_ipv4_per_interface(self) -> None:
        def fake_run(cmd: list[str]) -> str:
            if cmd == ["ipconfig", "getifaddr", "en0"]:
                return "192.168.1.10\n"
            if cmd == ["ipconfig", "getifaddr", "lo0"]:
                return "127.0.0.1\n"
            return ""

        with (
            patch.object(
                network.socket,
                "if_nameindex",
                return_value=[(1, "en0"), (2, "en0"), (3, "lo0")],
            ),
            patch.object(network, "_run", side_effect=fake_run),
            patch.object(
                network,
                "_ifconfig_address_map",
                return_value={"en0": ["192.168.1.10", "192.168.1.20"]},
            ),
        ):
            mapped = network._darwin_address_map()

        self.assertEqual(
            mapped,
            {
                "en0": ["192.168.1.10", "192.168.1.20"],
                "lo0": ["127.0.0.1"],
            },
        )

    def test_darwin_address_map_empty_oserror_and_invalid_names(self) -> None:
        with (
            patch.object(network.socket, "if_nameindex", side_effect=OSError("no interfaces")),
            patch.object(network, "_ifconfig_address_map", return_value={}),
        ):
            self.assertEqual(network._darwin_address_map(), {})

        with (
            patch.object(
                network.socket,
                "if_nameindex",
                return_value=[(1, ""), (2, "-bad"), (3, "en1")],
            ),
            patch.object(network, "_run", return_value="not-an-ip\n"),
            patch.object(network, "_ifconfig_address_map", return_value={"en1": ["10.0.0.5"]}),
        ):
            self.assertEqual(network._darwin_address_map(), {"en1": ["10.0.0.5"]})
