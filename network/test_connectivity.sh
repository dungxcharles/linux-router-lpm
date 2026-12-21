#!/usr/bin/env bash
# ==============================================================================
# network/test_connectivity.sh
#
# Read-only end-to-end connectivity verification between lrp-h1 (192.168.1.2)
# and lrp-h2 (192.168.2.2) across lrp-r1 and lrp-r2 using ping and traceroute.
# ==============================================================================

set -euo pipefail

NAMESPACES=(lrp-h1 lrp-r1 lrp-r2 lrp-h2)
PING_COUNT=4
WITH_LINKS=0

usage() {
    cat <<'EOF'
Usage: sudo bash network/test_connectivity.sh [options]

Options:
  -c, --count <N>   Number of ICMP echo requests per ping (default: 4)
  --with-links      Also test direct neighbor pings on all 3 subnets
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -c|--count)   PING_COUNT="$2"; shift 2 ;;
        --with-links) WITH_LINKS=1; shift ;;
        -h|--help)    usage; exit 0 ;;
        *) echo "Error: unknown argument '$1'" >&2; usage; exit 1 ;;
    esac
done

# --- Pre-flight checks --------------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/test_connectivity.sh must be run with root privileges." >&2
    exit 1
fi

for cmd in ip sysctl ping traceroute awk grep; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found." >&2
        exit 1
    fi
done

for ns in "${NAMESPACES[@]}"; do
    if ! ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        echo "Error: namespace '$ns' not found. Run 'sudo bash network/setup.sh' first." >&2
        exit 1
    fi
done

# --- IPv4 forwarding check ----------------------------------------------------
echo "=== IPv4 Forwarding Status (expected: routers=1, hosts=0) ==="
for ns in lrp-r1 lrp-r2 lrp-h1 lrp-h2; do
    printf "  %-8s: " "$ns"
    ip netns exec "$ns" sysctl net.ipv4.ip_forward
done

# --- Optional direct neighbor checks ------------------------------------------
if [[ "$WITH_LINKS" -eq 1 ]]; then
    echo ""
    echo "=== Direct Link Pings (Subnet 1, Subnet 2, Subnet 3) ==="
    echo "--- Subnet 1: lrp-h1 -> lrp-r1 (192.168.1.1) ---"
    ip netns exec lrp-h1 ping -c "$PING_COUNT" 192.168.1.1
    echo "--- Subnet 2: lrp-r1 -> lrp-r2 (10.0.0.2) ---"
    ip netns exec lrp-r1 ping -c "$PING_COUNT" 10.0.0.2
    echo "--- Subnet 3: lrp-r2 -> lrp-h2 (192.168.2.2) ---"
    ip netns exec lrp-r2 ping -c "$PING_COUNT" 192.168.2.2
fi

# --- End-to-end ping (both directions) ----------------------------------------
echo ""
echo "=== End-to-End Ping: lrp-h1 -> lrp-h2 (192.168.2.2) ==="
ip netns exec lrp-h1 ping -c "$PING_COUNT" 192.168.2.2

echo ""
echo "=== End-to-End Ping: lrp-h2 -> lrp-h1 (192.168.1.2) ==="
ip netns exec lrp-h2 ping -c "$PING_COUNT" 192.168.1.2

# --- End-to-end traceroute (both directions, -n disables reverse DNS) ---------
echo ""
echo "=== Traceroute: lrp-h1 -> lrp-h2 (expected: 192.168.1.1 -> 10.0.0.2 -> 192.168.2.2) ==="
ip netns exec lrp-h1 traceroute -n 192.168.2.2

echo ""
echo "=== Traceroute: lrp-h2 -> lrp-h1 (expected: 192.168.2.1 -> 10.0.0.1 -> 192.168.1.2) ==="
ip netns exec lrp-h2 traceroute -n 192.168.1.2

echo ""
echo "Connectivity verification PASSED (ping and traceroute succeeded in both directions)."
