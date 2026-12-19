import argparse
import csv
import ipaddress
import random
from pathlib import Path

PREFIX_LENGTHS = (
    list(range(8, 16))
    + list(range(16, 21)) * 4
    + list(range(21, 25)) * 12
    + list(range(25, 32)) * 3
    + [32] * 2
)

def make_prefix(ip_int: int, plen: int) -> tuple[int, int]:
    mask = (0xFFFFFFFF << (32 - plen)) & 0xFFFFFFFF if plen > 0 else 0
    return (ip_int & mask, plen)

def random_ip_int(rng: random.Random) -> int:
    first_octet = rng.randint(20, 99)
    return (first_octet << 24) | rng.randint(0, 0xFFFFFF)

def generate_routes(
    count: int,
    next_hops: list[tuple[str, str]],
    seed: int,
    include_default: bool,
) -> list[tuple[str, str, str]]:
    rng = random.Random(seed)
    seen: set[tuple[int, int]] = set()
    entries: list[tuple[int, int]] = []
    if include_default:
        seen.add((0, 0))
        entries.append((0, 0))
    overlap_target = min(count // 5, count - len(entries))
    while len(entries) < overlap_target:
        base_ip = random_ip_int(rng)
        for plen in (16, 20, 24, 28, 32):
            if len(entries) >= count:
                break
            entry = make_prefix(base_ip, plen)
            if entry not in seen:
                seen.add(entry)
                entries.append(entry)
    while len(entries) < count:
        entry = make_prefix(random_ip_int(rng), rng.choice(PREFIX_LENGTHS))
        if entry not in seen:
            seen.add(entry)
            entries.append(entry)
    rng.shuffle(entries)
    rows = []
    for net_int, plen in entries:
        prefix_str = f"{ipaddress.IPv4Address(net_int)}/{plen}"
        nh, iface = rng.choice(next_hops)
        rows.append((prefix_str, nh, iface))
    return rows

def parse_next_hops(raw: str) -> list[tuple[str, str]]:
    result = []
    for item in raw.split(","):
        nh, iface = item.strip().split(":")
        result.append((nh.strip(), iface.strip()))
    return result

def main() -> None:
    parser = argparse.ArgumentParser(description="Generate IPv4 routing table CSV for LPM.")
    parser.add_argument("-n", "--count", type=int, default=10000)
    parser.add_argument("-o", "--output", type=Path, default=Path("data/routes.csv"))
    parser.add_argument("-s", "--seed", type=int, default=42)
    parser.add_argument(
        "--next-hops",
        type=str,
        default="10.0.2.2:veth-r1-r2",
        help="Comma-separated next_hop:interface pairs",
    )
    parser.add_argument("--no-default", action="store_true", help="Exclude 0.0.0.0/0")
    args = parser.parse_args()
    next_hops = parse_next_hops(args.next_hops)
    rows = generate_routes(args.count, next_hops, args.seed, not args.no_default)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["prefix", "next_hop", "interface"])
        writer.writerows(rows)
    print(f"Generated {len(rows)} unique routes -> {args.output}")

if __name__ == "__main__":
    main()