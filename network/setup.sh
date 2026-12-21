#!/usr/bin/env bash
# ==============================================================================
# network/setup.sh
#
# Build the 2-router, 3-subnet Linux Router topology using Network Namespaces:
#   lrp-h1 (192.168.1.2/24) --- lrp-r1 (192.168.1.1/24 | 10.0.0.1/30)
#                          --- lrp-r2 (10.0.0.2/30    | 192.168.2.1/24)
#                          --- lrp-h2 (192.168.2.2/24)
#
# Safety guarantees:
# - Never modifies the host default namespace (interfaces, routes, firewall,
#   or host net.ipv4.ip_forward).
# - Aborts immediately if any target namespace or temporary veth name already
#   exists so an active topology is never overwritten.
# ==============================================================================

set -euo pipefail

NAMESPACES=(lrp-h1 lrp-r1 lrp-r2 lrp-h2)
TEMP_VETHS=(lrp-veth-h1 lrp-veth-r1a lrp-veth-r1b lrp-veth-r2a lrp-veth-r2b lrp-veth-h2)

usage() {
    cat <<'EOF'
Usage: sudo bash network/setup.sh

Creates 4 isolated Linux network namespaces (lrp-h1, lrp-r1, lrp-r2, lrp-h2),
connects them with 3 veth pairs across 3 IPv4 subnets, configures static routes
and default gateways, and enables IPv4 forwarding inside lrp-r1 and lrp-r2 only.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

# --- Pre-flight safety checks -------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/setup.sh must be run with root privileges (e.g., sudo bash network/setup.sh)." >&2
    exit 1
fi

for cmd in ip sysctl awk grep; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found in PATH." >&2
        exit 1
    fi
done

for ns in "${NAMESPACES[@]}"; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        echo "Error: network namespace '$ns' already exists." >&2
        echo "Aborting to protect existing topology. Run 'sudo bash network/cleanup.sh' first if you want a clean rebuild." >&2
        exit 1
    fi
done

for iface in "${TEMP_VETHS[@]}"; do
    if ip link show dev "$iface" >/dev/null 2>&1; then
        echo "Error: host interface '$iface' already exists. Aborting to avoid name collision." >&2
        exit 1
    fi
done

# --- Step 1: Create 4 isolated network namespaces -----------------------------
echo "[1/8] Creating 4 network namespaces: ${NAMESPACES[*]}..."
for ns in "${NAMESPACES[@]}"; do
    ip netns add "$ns"
done

# --- Step 2: Create 3 veth pairs (in DOWN state) ------------------------------
echo "[2/8] Creating 3 virtual Ethernet (veth) pairs..."
ip link add lrp-veth-h1 type veth peer name lrp-veth-r1a
ip link add lrp-veth-r1b type veth peer name lrp-veth-r2a
ip link add lrp-veth-r2b type veth peer name lrp-veth-h2

# --- Step 3: Move each veth endpoint into its target namespace ----------------
echo "[3/8] Moving veth endpoints into namespaces..."
ip link set lrp-veth-h1 netns lrp-h1
ip link set lrp-veth-r1a netns lrp-r1
ip link set lrp-veth-r1b netns lrp-r1
ip link set lrp-veth-r2a netns lrp-r2
ip link set lrp-veth-r2b netns lrp-r2
ip link set lrp-veth-h2 netns lrp-h2

# --- Step 4: Rename interfaces cleanly to eth0 / eth1 while DOWN --------------
echo "[4/8] Renaming interfaces to eth0/eth1 inside namespaces..."
ip netns exec lrp-h1 ip link set dev lrp-veth-h1 name eth0
ip netns exec lrp-r1 ip link set dev lrp-veth-r1a name eth0
ip netns exec lrp-r1 ip link set dev lrp-veth-r1b name eth1
ip netns exec lrp-r2 ip link set dev lrp-veth-r2a name eth0
ip netns exec lrp-r2 ip link set dev lrp-veth-r2b name eth1
ip netns exec lrp-h2 ip link set dev lrp-veth-h2 name eth0

# --- Step 5: Bring up loopback (lo) in all 4 namespaces -----------------------
echo "[5/8] Enabling loopback interfaces (lo)..."
for ns in "${NAMESPACES[@]}"; do
    ip netns exec "$ns" ip link set dev lo up
done

# --- Step 6: Assign IPv4 CIDR addresses for all 3 subnets ---------------------
echo "[6/8] Assigning IPv4 addresses (Subnet 1: 192.168.1.0/24, Subnet 2: 10.0.0.0/30, Subnet 3: 192.168.2.0/24)..."
ip netns exec lrp-h1 ip addr add 192.168.1.2/24 dev eth0
ip netns exec lrp-r1 ip addr add 192.168.1.1/24 dev eth0
ip netns exec lrp-r1 ip addr add 10.0.0.1/30 dev eth1
ip netns exec lrp-r2 ip addr add 10.0.0.2/30 dev eth0
ip netns exec lrp-r2 ip addr add 192.168.2.1/24 dev eth1
ip netns exec lrp-h2 ip addr add 192.168.2.2/24 dev eth0

# --- Step 7: Bring up all eth0 / eth1 links -----------------------------------
echo "[7/8] Bringing up eth0/eth1 interfaces..."
ip netns exec lrp-h1 ip link set dev eth0 up
ip netns exec lrp-r1 ip link set dev eth0 up
ip netns exec lrp-r1 ip link set dev eth1 up
ip netns exec lrp-r2 ip link set dev eth0 up
ip netns exec lrp-r2 ip link set dev eth1 up
ip netns exec lrp-h2 ip link set dev eth0 up

# --- Step 8: Configure default gateways, static routes, and IPv4 forwarding ---
echo "[8/8] Configuring default gateways, static routes, and per-namespace IPv4 forwarding..."
# Default gateways for end hosts
ip netns exec lrp-h1 ip route add default via 192.168.1.1 dev eth0
ip netns exec lrp-h2 ip route add default via 192.168.2.1 dev eth0

# Static routes on routers for remote LAN subnets (no default routes between r1 and r2 to prevent loops)
ip netns exec lrp-r1 ip route add 192.168.2.0/24 via 10.0.0.2 dev eth1
ip netns exec lrp-r2 ip route add 192.168.1.0/24 via 10.0.0.1 dev eth0

# Explicitly disable IPv4 forwarding on hosts (important when host init_net has ip_forward=1, e.g., Docker)
# and enable IPv4 forwarding only inside router namespaces.
ip netns exec lrp-h1 sysctl -q -w net.ipv4.ip_forward=0
ip netns exec lrp-h2 sysctl -q -w net.ipv4.ip_forward=0
ip netns exec lrp-r1 sysctl -q -w net.ipv4.ip_forward=1
ip netns exec lrp-r2 sysctl -q -w net.ipv4.ip_forward=1

echo ""
echo "Topology setup completed successfully."
echo "Next steps:"
echo "  1. Test connectivity : sudo bash network/test_connectivity.sh"
echo "  2. Backup r1 routes  : sudo bash network/backup_routes.sh"
