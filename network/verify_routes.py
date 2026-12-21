#!/usr/bin/env python3
"""Verify that routes in CSV match actual 'proto 100' routes in the Linux kernel.

Compares the exact set of normalized (prefix/prefixlen, next_hop, interface)
tuples from the input CSV against 'ip -j -4 route show proto <id>' inside the
target router namespace (or an offline JSON dump via --kernel-json for testing
without sudo).
"""

from __future__ import annotations

import argparse
import csv
import ipaddress
import json
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = REPO_ROOT / "data" / "routes_lrp_r1.csv"


def normalize_prefix(dst: str) -> str:
    """Normalize iproute2 dst strings (e.g. '20.36.89.52' -> '20.36.89.52/32')."""
    if dst == "default":
        return "0.0.0.0/0"
    if "/" not in dst:
        dst = f"{dst}/32"
    net = ipaddress.IPv4Network(dst, strict=False)
    return f"{net.network_address}/{net.prefixlen}"


def load_csv_route_set(csv_path: Path) -> set[tuple[str, str, str]]:
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")
    routes: set[tuple[str, str, str]] = set()
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            prefix = normalize_prefix(row["prefix"].strip())
            nh = row["next_hop"].strip()
            iface = row["interface"].strip()
            routes.add((prefix, nh, iface))
    return routes


def parse_kernel_json(entries: list[dict]) -> set[tuple[str, str, str]]:
    routes: set[tuple[str, str, str]] = set()
    for item in entries:
        dst = item.get("dst")
        if not dst:
            continue
        prefix = normalize_prefix(str(dst))
        nh = str(item.get("gateway", ""))
        iface = str(item.get("dev", ""))
        routes.add((prefix, nh, iface))
    return routes


def load_kernel_route_set(netns: str | None, proto: int, kernel_json: Path | None) -> set[tuple[str, str, str]]:
    if kernel_json is not None:
        if not kernel_json.exists():
            raise FileNotFoundError(f"Kernel JSON file not found: {kernel_json}")
        entries = json.loads(kernel_json.read_text(encoding="utf-8"))
        return parse_kernel_json(entries)

    cmd = ["ip", "-j", "-4", "route", "show", "proto", str(proto)]
    if netns:
        cmd = ["ip", "netns", "exec", netns, *cmd]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = proc.stderr.strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"Command `{' '.join(cmd)}` failed: {err}")
    entries = json.loads(proc.stdout or "[]")
    return parse_kernel_json(entries)


def verify_route_sets(
    csv_routes: set[tuple[str, str, str]],
    kernel_routes: set[tuple[str, str, str]],
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    missing = sorted(csv_routes - kernel_routes)
    extra = sorted(kernel_routes - csv_routes)
    return missing, extra


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify exact set equality between route CSV and Linux kernel proto routes."
    )
    parser.add_argument("--netns", type=str, default="lrp-r1", help="Target router namespace (default: lrp-r1)")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Expected CSV route file")
    parser.add_argument("--proto", type=int, default=100, help="Protocol ID to filter in kernel (default: 100)")
    parser.add_argument(
        "--kernel-json",
        type=Path,
        default=None,
        help="Optional offline JSON file (output of `ip -j -4 route show proto <id>`) for non-sudo testing",
    )
    args = parser.parse_args()

    try:
        csv_routes = load_csv_route_set(args.csv)
        kernel_routes = load_kernel_route_set(args.netns, args.proto, args.kernel_json)
    except (FileNotFoundError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"Verification ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    missing, extra = verify_route_sets(csv_routes, kernel_routes)
    source = str(args.kernel_json) if args.kernel_json else f"netns:{args.netns} (proto {args.proto})"
    print(
        f"CSV routes: {len(csv_routes)} | Kernel routes [{source}]: {len(kernel_routes)} | "
        f"Missing: {len(missing)} | Extra: {len(extra)}"
    )

    if missing or extra:
        if missing:
            print("First missing routes (in CSV but not in kernel):")
            for r in missing[:10]:
                print(f"  prefix={r[0]} via={r[1] or 'direct'} dev={r[2]}")
        if extra:
            print("First extra routes (in kernel but not in CSV):")
            for r in extra[:10]:
                print(f"  prefix={r[0]} via={r[1] or 'direct'} dev={r[2]}")
        sys.exit(1)

    print(f"EXACT SET MATCH: {len(csv_routes)}/{len(csv_routes)} routes verified (prefix, next_hop, interface).")


if __name__ == "__main__":
    main()
