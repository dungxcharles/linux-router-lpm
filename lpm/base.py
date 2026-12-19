from abc import ABC, abstractmethod
import csv
from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path
import subprocess

@dataclass(frozen=True, slots=True)
class Route:
    prefix: str
    next_hop: str
    interface: str

def ip_to_int(ip_str: str) -> int:
    return int(ipaddress.IPv4Address(ip_str))

def parse_cidr(cidr: str) -> tuple[int, int, int]:
    if cidr == "default":
        return 0, 0, 0
    if "/" not in cidr:
        cidr = f"{cidr}/32"
    net = ipaddress.IPv4Network(cidr, strict=False)
    plen = net.prefixlen
    mask = (0xFFFFFFFF << (32 - plen)) & 0xFFFFFFFF if plen > 0 else 0
    return int(net.network_address), mask, plen

class LPMTable(ABC):
    @abstractmethod
    def insert(self, prefix: str, route: Route) -> None:
        pass

    @abstractmethod
    def lookup(self, ip_int: int) -> Route | None:
        pass

    def lookup_str(self, ip_str: str) -> Route | None:
        return self.lookup(ip_to_int(ip_str))

    def load_csv(self, csv_path: str | Path) -> int:
        count = 0
        with Path(csv_path).open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                route = Route(
                    prefix=row["prefix"].strip(),
                    next_hop=row["next_hop"].strip(),
                    interface=row["interface"].strip(),
                )
                self.insert(route.prefix, route)
                count += 1
        return count

    def load_linux(self, netns: str | None = None) -> int:
        cmd = ["ip", "-j", "-4", "route", "show"]
        if netns:
            cmd = ["ip", "netns", "exec", netns, *cmd]
        raw = subprocess.check_output(cmd, text=True)
        entries = json.loads(raw)
        seen: set[tuple[int, int]] = set()
        count = 0
        for item in entries:
            dst = item.get("dst")
            dev = item.get("dev", "")
            if not dst or not dev:
                continue
            net_int, _, plen = parse_cidr(dst)
            if (net_int, plen) in seen:
                continue
            seen.add((net_int, plen))
            norm_prefix = f"{ipaddress.IPv4Address(net_int)}/{plen}"
            route = Route(
                prefix=norm_prefix,
                next_hop=item.get("gateway", ""),
                interface=dev,
            )
            self.insert(norm_prefix, route)
            count += 1
        return count