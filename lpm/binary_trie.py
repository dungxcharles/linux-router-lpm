from lpm.base import LPMTable, Route, parse_cidr

class _TrieNode:
    __slots__ = ("left", "right", "route")

    def __init__(self) -> None:
        self.left: _TrieNode | None = None
        self.right: _TrieNode | None = None
        self.route: Route | None = None

class BinaryTrieLPM(LPMTable):
    def __init__(self) -> None:
        self._root = _TrieNode()
        self._route_count = 0
        self._node_count = 1
        self._max_depth = 0

    def insert(self, prefix: str, route: Route) -> None:
        net_int, _, plen = parse_cidr(prefix)
        node = self._root
        for shift in range(31, 31 - plen, -1):
            if (net_int >> shift) & 1:
                if node.right is None:
                    node.right = _TrieNode()
                    self._node_count += 1
                node = node.right
            else:
                if node.left is None:
                    node.left = _TrieNode()
                    self._node_count += 1
                node = node.left
        if node.route is None:
            self._route_count += 1
        node.route = route
        if plen > self._max_depth:
            self._max_depth = plen

    def lookup(self, ip_int: int) -> Route | None:
        node = self._root
        best_route = node.route
        for shift in range(31, -1, -1):
            node = node.right if (ip_int >> shift) & 1 else node.left
            if node is None:
                break
            if node.route is not None:
                best_route = node.route
        return best_route

    def stats(self) -> dict[str, int]:
        return {
            "routes": self._route_count,
            "nodes": self._node_count,
            "max_depth": self._max_depth,
        }

    def __len__(self) -> int:
        return self._route_count