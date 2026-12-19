import argparse
import csv
import ipaddress
import json
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lpm import BinaryTrieLPM, LinearLPM, Route, parse_cidr

SKIP_ROUTE_TYPES = {"local", "broadcast", "anycast", "multicast"}

def linux_route_lookup(ip_str: str, netns: str | None) -> tuple[Route | None, str]:
    cmd = ["ip", "-j", "-4", "route", "get", "fibmatch", ip_str]
    if netns:
        cmd = ["ip", "netns", "exec", netns, *cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        lower_err = stderr.lower()
        if "network is unreachable" in lower_err or "no route to host" in lower_err:
            return None, "no_route"
        raise RuntimeError(
            f"Command `{' '.join(cmd)}` failed: {stderr or f'exit code {proc.returncode}'}"
        )
    entries = json.loads(proc.stdout)
    if not entries:
        return None, "no_route"
    item = entries[0]
    route_type = item.get("type", "")
    if route_type in SKIP_ROUTE_TYPES:
        return None, f"skip:{route_type}"
    dst = item.get("dst")
    dev = item.get("dev", "")
    if not dst or not dev:
        return None, f"skip:{route_type or 'special'}"
    net_int, _, plen = parse_cidr(dst)
    norm_prefix = f"{ipaddress.IPv4Address(net_int)}/{plen}"
    return Route(
        prefix=norm_prefix,
        next_hop=item.get("gateway", ""),
        interface=dev,
    ), ""

def sample_test_ips(csv_path: Path | None, count: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    ips: list[str] = []
    if csv_path and csv_path.exists():
        with csv_path.open("r", encoding="utf-8") as f:
            prefixes = [row["prefix"].strip() for row in csv.DictReader(f)]
        picked = rng.sample(prefixes, min(count * 3 // 4, len(prefixes)))
        for prefix in picked:
            net_int, _, plen = parse_cidr(prefix)
            if plen == 0:
                ips.append(f"{rng.randint(100, 120)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}")
            else:
                host_max = (1 << (32 - plen)) - 1
                offset = rng.randint(0, host_max) if host_max > 0 else 0
                ips.append(str(ipaddress.IPv4Address(net_int | offset)))
    while len(ips) < count:
        ip_int = (rng.randint(20, 120) << 24) | rng.randint(1, 0xFFFFFE)
        ips.append(str(ipaddress.IPv4Address(ip_int)))
    return ips

def format_route(route: Route | None) -> str:
    if route is None:
        return "NO ROUTE"
    nh = route.next_hop if route.next_hop else "direct"
    return f"{route.prefix} via {nh} dev {route.interface}"

def verify_single_ip(ip_str: str, trie: BinaryTrieLPM, linear: LinearLPM, netns: str | None) -> int:
    trie_res = trie.lookup_str(ip_str)
    linear_res = linear.lookup_str(ip_str)
    linux_res, note = linux_route_lookup(ip_str, netns)
    print(f"Destination IP : {ip_str}")
    print(f"Binary Trie    : {format_route(trie_res)}")
    print(f"Linear Search  : {format_route(linear_res)}")
    note_label = ""
    if note.startswith("skip:"):
        note_label = f" ({note.split(':', 1)[1]})"
    print(f"Linux Kernel   : {format_route(linux_res)}{note_label}")
    if note.startswith("skip:"):
        reason = note.split(":", 1)[1]
        print(f"Result         : SKIPPED ({reason} route)")
        return 0
    matched = (trie_res == linux_res) and (linear_res == linux_res)
    print(f"Result         : {'MATCH - PASSED' if matched else 'MISMATCH - FAILED'}")
    return 0 if matched else 1

def main() -> None:
    parser = argparse.ArgumentParser(description="Verify LPM implementations against Linux ip route get.")
    parser.add_argument("--netns", type=str, default=None, help="Linux network namespace (e.g. r1)")
    parser.add_argument("--csv", type=Path, default=ROOT / "data" / "routes.csv", help="CSV used to sample test IPs")
    parser.add_argument("--from-csv", action="store_true", help="Load LPM table from CSV instead of Linux kernel")
    parser.add_argument("-n", "--count", type=int, default=200, help="Number of IPs to verify in batch mode")
    parser.add_argument("--ip", type=str, default=None, help="Verify a single IP (demo mode)")
    parser.add_argument("-s", "--seed", type=int, default=42)
    args = parser.parse_args()
    trie = BinaryTrieLPM()
    linear = LinearLPM()
    if args.from_csv:
        loaded = trie.load_csv(args.csv)
        linear.load_csv(args.csv)
        source_label = str(args.csv)
    else:
        loaded = trie.load_linux(args.netns)
        linear.load_linux(args.netns)
        source_label = f"netns:{args.netns}" if args.netns else "host kernel"
    print(f"Loaded {loaded} routes from {source_label} | Trie stats: {trie.stats()}")
    if args.ip:
        sys.exit(verify_single_ip(args.ip, trie, linear, args.netns))
    test_ips = sample_test_ips(args.csv, args.count, args.seed)
    passed = 0
    skipped = 0
    mismatches: list[tuple[str, Route | None, Route | None, Route | None]] = []
    for ip_str in test_ips:
        trie_res = trie.lookup_str(ip_str)
        linear_res = linear.lookup_str(ip_str)
        linux_res, note = linux_route_lookup(ip_str, args.netns)
        if note.startswith("skip:"):
            skipped += 1
            continue
        if trie_res == linux_res and linear_res == linux_res:
            passed += 1
        else:
            mismatches.append((ip_str, trie_res, linear_res, linux_res))
    checked = len(test_ips) - skipped
    print(f"Verified {checked} IPs (skipped {skipped} special): {passed}/{checked} MATCHED")
    if mismatches:
        print("First mismatches:")
        for ip_str, t_res, lin_res, l_res in mismatches[:10]:
            print(
                f"  {ip_str} | Trie: {format_route(t_res)} | "
                f"Linear: {format_route(lin_res)} | Linux: {format_route(l_res)}"
            )
        sys.exit(1)

if __name__ == "__main__":
    main()