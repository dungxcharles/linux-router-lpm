from lpm.base import LPMTable, Route, parse_cidr

class LinearLPM(LPMTable):
    def __init__(self) -> None:
        self._entries: list[tuple[int, int, int, Route]] = []
        self._index: dict[tuple[int, int], int] = {}

    def insert(self, prefix: str, route: Route) -> None:
        net_int, mask, plen = parse_cidr(prefix)
        key = (net_int, plen)
        entry = (net_int, mask, plen, route)
        idx = self._index.get(key)
        if idx is None:
            self._index[key] = len(self._entries)
            self._entries.append(entry)
        else:
            self._entries[idx] = entry

    def lookup(self, ip_int: int) -> Route | None:
        best_route: Route | None = None
        best_len = -1
        for net_int, mask, plen, route in self._entries:
            if (ip_int & mask) == net_int and plen > best_len:
                best_len = plen
                best_route = route
        return best_route

    def __len__(self) -> int:
        return len(self._entries)