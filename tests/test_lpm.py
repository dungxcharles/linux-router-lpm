import json
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lpm import BinaryTrieLPM, LinearLPM, Route, ip_to_int, parse_cidr
from tests.verify import linux_route_lookup

class TestLPMAlgorithms(unittest.TestCase):
    def _tables(self) -> list[tuple[str, LinearLPM | BinaryTrieLPM]]:
        return [("LinearLPM", LinearLPM()), ("BinaryTrieLPM", BinaryTrieLPM())]

    def test_empty_table(self) -> None:
        for name, table in self._tables():
            with self.subTest(impl=name):
                self.assertIsNone(table.lookup_str("10.0.0.1"))
                self.assertEqual(len(table), 0)

    def test_overlapping_prefixes_and_default(self) -> None:
        routes = [
            Route("0.0.0.0/0", "10.0.2.2", "eth0"),
            Route("192.168.0.0/16", "10.0.2.3", "eth1"),
            Route("192.168.2.0/24", "10.0.2.4", "eth2"),
            Route("192.168.2.128/25", "10.0.2.5", "eth3"),
            Route("192.168.2.150/32", "10.0.2.6", "eth4"),
        ]
        cases = [
            ("8.8.8.8", "0.0.0.0/0"),
            ("192.168.1.10", "192.168.0.0/16"),
            ("192.168.2.127", "192.168.2.0/24"),
            ("192.168.2.128", "192.168.2.128/25"),
            ("192.168.2.150", "192.168.2.150/32"),
            ("192.168.2.255", "192.168.2.128/25"),
        ]
        for name, table in self._tables():
            for r in routes:
                table.insert(r.prefix, r)
            with self.subTest(impl=name):
                for ip, expected_prefix in cases:
                    matched = table.lookup_str(ip)
                    self.assertIsNotNone(matched)
                    self.assertEqual(matched.prefix, expected_prefix)

    def test_no_default_miss(self) -> None:
        for name, table in self._tables():
            table.insert("10.10.0.0/16", Route("10.10.0.0/16", "10.0.2.2", "eth0"))
            with self.subTest(impl=name):
                self.assertIsNone(table.lookup_str("10.11.0.1"))
                self.assertIsNone(table.lookup_str("0.0.0.0"))

    def test_bit_boundaries(self) -> None:
        routes = [
            Route("0.0.0.0/1", "10.0.2.2", "eth0"),
            Route("128.0.0.0/1", "10.0.2.3", "eth1"),
            Route("0.0.0.0/32", "10.0.2.4", "eth2"),
            Route("255.255.255.255/32", "10.0.2.5", "eth3"),
        ]
        cases = [
            ("0.0.0.0", "0.0.0.0/32"),
            ("0.0.0.1", "0.0.0.0/1"),
            ("127.255.255.255", "0.0.0.0/1"),
            ("128.0.0.0", "128.0.0.0/1"),
            ("255.255.255.254", "128.0.0.0/1"),
            ("255.255.255.255", "255.255.255.255/32"),
        ]
        for name, table in self._tables():
            for r in routes:
                table.insert(r.prefix, r)
            with self.subTest(impl=name):
                for ip, expected in cases:
                    matched = table.lookup_str(ip)
                    self.assertIsNotNone(matched)
                    self.assertEqual(matched.prefix, expected)

    def test_overwrite_preserves_count(self) -> None:
        for name, table in self._tables():
            with self.subTest(impl=name):
                table.insert("20.1.0.0/16", Route("20.1.0.0/16", "10.0.2.2", "eth0"))
                table.insert("20.1.0.0/16", Route("20.1.0.0/16", "10.0.2.9", "eth1"))
                self.assertEqual(len(table), 1)
                matched = table.lookup_str("20.1.5.5")
                self.assertIsNotNone(matched)
                self.assertEqual(matched.next_hop, "10.0.2.9")
                self.assertEqual(matched.interface, "eth1")

    def test_cross_validate_on_routes_csv(self) -> None:
        csv_path = ROOT / "data" / "routes.csv"
        if not csv_path.exists():
            self.skipTest("data/routes.csv not found; run data/generate_routes.py first")
        linear = LinearLPM()
        trie = BinaryTrieLPM()
        self.assertEqual(linear.load_csv(csv_path), trie.load_csv(csv_path))
        rng = random.Random(123)
        sample_ips: list[int] = [ip_to_int("1.1.1.1"), ip_to_int("255.255.255.254")]
        with csv_path.open("r", encoding="utf-8") as f:
            lines = f.read().splitlines()[1:]
        for line in rng.sample(lines, min(1000, len(lines))):
            prefix = line.split(",")[0]
            net_int, _, plen = parse_cidr(prefix)
            host_bits = (1 << (32 - plen)) - 1 if plen < 32 else 0
            sample_ips.append(net_int | (rng.randint(0, host_bits) if host_bits else 0))
        for _ in range(1000):
            sample_ips.append((rng.randint(20, 99) << 24) | rng.randint(0, 0xFFFFFF))
        for ip_int in sample_ips:
            self.assertEqual(trie.lookup(ip_int), linear.lookup(ip_int))

class TestVerifyLinuxLookup(unittest.TestCase):
    def _mock_proc(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=["ip"], returncode=returncode, stdout=stdout, stderr=stderr)

    def test_unicast_default_and_host_routes(self) -> None:
        cases = [
            (
                [{"dst": "20.10.5.0/24", "gateway": "10.0.2.2", "dev": "veth-r1-r2"}],
                Route("20.10.5.0/24", "10.0.2.2", "veth-r1-r2"),
            ),
            (
                [{"dst": "default", "gateway": "10.0.2.2", "dev": "veth-r1-r2"}],
                Route("0.0.0.0/0", "10.0.2.2", "veth-r1-r2"),
            ),
            (
                [{"dst": "55.35.139.29", "gateway": "10.0.2.2", "dev": "veth-r1-r2"}],
                Route("55.35.139.29/32", "10.0.2.2", "veth-r1-r2"),
            ),
        ]
        for payload, expected in cases:
            with patch("tests.verify.subprocess.run", return_value=self._mock_proc(stdout=json.dumps(payload))):
                route, note = linux_route_lookup("20.10.5.1", "r1")
                self.assertEqual(route, expected)
                self.assertEqual(note, "")

    def test_skip_local_and_broadcast_routes(self) -> None:
        for rtype, dst in (("local", "10.0.1.1"), ("broadcast", "10.0.1.255")):
            payload = [{"type": rtype, "dst": dst, "dev": "veth-r1-h1"}]
            with patch("tests.verify.subprocess.run", return_value=self._mock_proc(stdout=json.dumps(payload))):
                route, note = linux_route_lookup(dst, "r1")
                self.assertIsNone(route)
                self.assertEqual(note, f"skip:{rtype}")

    def test_unreachable_returns_no_route(self) -> None:
        proc = self._mock_proc(returncode=2, stderr="RTNETLINK answers: Network is unreachable\n")
        with patch("tests.verify.subprocess.run", return_value=proc):
            route, note = linux_route_lookup("8.8.8.8", "r1")
            self.assertIsNone(route)
            self.assertEqual(note, "no_route")

    def test_command_error_raises_runtime_error(self) -> None:
        proc = self._mock_proc(returncode=1, stderr='Cannot open network namespace "r1": Permission denied\n')
        with patch("tests.verify.subprocess.run", return_value=proc):
            with self.assertRaises(RuntimeError):
                linux_route_lookup("20.10.5.1", "r1")

if __name__ == "__main__":
    unittest.main()