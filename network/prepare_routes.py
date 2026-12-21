#!/usr/bin/env python3
"""Validate a routing CSV and generate iproute2 add/del batch files.

Packaged from Step 4 of the Final Integration workflow:
- Strictly validates IPv4 CIDR syntax (no non-zero host bits).
- Rejects duplicate prefixes and default route 0.0.0.0/0 (unless --allow-default).
- Rejects any prefix overlapping protected local/static/loopback subnets.
- Verifies next_hop and interface match the lrp-r1 -> lrp-r2 topology.
- Emits iproute2 batch files using 'route add' / 'route del' with 'proto 100'
  (never 'route replace' or 'route flush').
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import ipaddress
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = REPO_ROOT / "data" / "routes_lrp_r1.csv"
DEFAULT_ADD_BATCH = REPO_ROOT / "data" / "routes_lrp_r1_add.batch"
DEFAULT_DEL_BATCH = REPO_ROOT / "data" / "routes_lrp_r1_del.batch"
DEFAULT_PROTECTED = "192.168.1.0/24,10.0.0.0/30,192.168.2.0/24,127.0.0.0/8"
RESERVED_PROTOS = {0, 2, 3}  # unspec, kernel, boot


def parse_protected_subnets(raw: str) -> list[ipaddress.IPv4Network]:
    nets: list[ipaddress.IPv4Network] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        nets.append(ipaddress.IPv4Network(item, strict=True))
    return nets


def prepare_batches(
    csv_path: Path,
    add_batch_path: Path,
    del_batch_path: Path,
    expected_next_hop: str,
    expected_interface: str,
    proto: int,
    protected_nets: list[ipaddress.IPv4Network],
    allow_default: bool = False,
) -> tuple[int, Counter[int]]:
    if proto < 1 or proto > 255 or proto in RESERVED_PROTOS:
        raise ValueError(
            f"Invalid protocol ID {proto}: must be 1..255 and not reserved {sorted(RESERVED_PROTOS)}."
        )
    # Validate expected next hop is a legal IPv4 unicast address
    ipaddress.IPv4Address(expected_next_hop)

    if not csv_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {csv_path}")

    seen: set[tuple[int, int]] = set()
    plens: Counter[int] = Counter()
    add_lines: list[str] = []
    del_lines: list[str] = []

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required_cols = {"prefix", "next_hop", "interface"}
        if reader.fieldnames is None or not required_cols.issubset(set(reader.fieldnames)):
            raise ValueError(
                f"CSV must have header columns {sorted(required_cols)}; found {reader.fieldnames}"
            )

        for row_num, row in enumerate(reader, start=2):
            prefix_raw = (row.get("prefix") or "").strip()
            nh = (row.get("next_hop") or "").strip()
            iface = (row.get("interface") or "").strip()

            if not prefix_raw or not nh or not iface:
                raise ValueError(f"Row {row_num}: empty field in {row}")

            # Strict CIDR validation (rejects host bits set to 1)
            try:
                net = ipaddress.IPv4Network(prefix_raw, strict=True)
            except ValueError as exc:
                raise ValueError(f"Row {row_num}: invalid strict IPv4 CIDR '{prefix_raw}': {exc}") from exc

            if net.prefixlen == 0 and not allow_default:
                raise ValueError(
                    f"Row {row_num}: default route '{prefix_raw}' is disallowed (pass --allow-default to include)."
                )

            # Validate next_hop and outgoing interface match lrp-r1 design
            try:
                ipaddress.IPv4Address(nh)
            except ValueError as exc:
                raise ValueError(f"Row {row_num}: invalid IPv4 next_hop '{nh}': {exc}") from exc

            if nh != expected_next_hop:
                raise ValueError(
                    f"Row {row_num}: next_hop '{nh}' != expected '{expected_next_hop}'"
                )
            if iface != expected_interface:
                raise ValueError(
                    f"Row {row_num}: interface '{iface}' != expected '{expected_interface}'"
                )

            # Duplicate prefix check
            key = (int(net.network_address), net.prefixlen)
            if key in seen:
                raise ValueError(f"Row {row_num}: duplicate prefix '{net}'")
            seen.add(key)

            # Conflict check against connected, static, and loopback subnets
            if net.prefixlen > 0:
                for prot in protected_nets:
                    if net.overlaps(prot):
                        raise ValueError(
                            f"Row {row_num}: prefix '{net}' conflicts with protected subnet '{prot}'"
                        )

            norm_prefix = f"{net.network_address}/{net.prefixlen}"
            plens[net.prefixlen] += 1
            add_lines.append(f"route add {norm_prefix} via {nh} dev {iface} proto {proto}\n")
            del_lines.append(f"route del {norm_prefix} via {nh} dev {iface} proto {proto}\n")

    if not add_lines:
        raise ValueError(f"CSV file '{csv_path}' contains 0 routes.")

    # Write output files only after all rows pass validation
    add_batch_path.parent.mkdir(parents=True, exist_ok=True)
    del_batch_path.parent.mkdir(parents=True, exist_ok=True)
    with add_batch_path.open("w", encoding="utf-8", newline="\n") as f:
        f.writelines(add_lines)
    with del_batch_path.open("w", encoding="utf-8", newline="\n") as f:
        f.writelines(del_lines)

    return len(add_lines), plens


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate route CSV for lrp-r1 and generate iproute2 add/del batch files."
    )
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Input CSV file")
    parser.add_argument("--add-batch", type=Path, default=DEFAULT_ADD_BATCH, help="Output iproute2 add batch file")
    parser.add_argument("--del-batch", type=Path, default=DEFAULT_DEL_BATCH, help="Output iproute2 del batch file")
    parser.add_argument("--expected-next-hop", type=str, default="10.0.0.2", help="Expected next-hop IP on lrp-r1")
    parser.add_argument("--expected-interface", type=str, default="eth1", help="Expected outgoing interface on lrp-r1")
    parser.add_argument("--proto", type=int, default=100, help="Custom iproute2 protocol ID (default: 100)")
    parser.add_argument(
        "--protected",
        type=str,
        default=DEFAULT_PROTECTED,
        help="Comma-separated CIDR subnets that must not overlap any generated route",
    )
    parser.add_argument(
        "--allow-default",
        action="store_true",
        help="Allow 0.0.0.0/0 in input CSV (disallowed by default to match --no-default)",
    )
    args = parser.parse_args()

    try:
        protected_nets = parse_protected_subnets(args.protected)
        count, plens = prepare_batches(
            csv_path=args.csv,
            add_batch_path=args.add_batch,
            del_batch_path=args.del_batch,
            expected_next_hop=args.expected_next_hop,
            expected_interface=args.expected_interface,
            proto=args.proto,
            protected_nets=protected_nets,
            allow_default=args.allow_default,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"Validation FAILED: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Conflict check PASSED: 0 conflicts, {count} unique routes validated (proto {args.proto}).")
    print(f"Prefix length range : /{min(plens)} .. /{max(plens)} (default /0 count: {plens.get(0, 0)})")
    print(f"Top prefix lengths  : {plens.most_common(8)}")
    print(f"Add batch written   : {args.add_batch}")
    print(f"Del batch written   : {args.del_batch}")


if __name__ == "__main__":
    main()
