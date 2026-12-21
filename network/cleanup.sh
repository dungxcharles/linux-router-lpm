#!/usr/bin/env bash
# ==============================================================================
# network/cleanup.sh
#
# Full rollback of the Linux Router project topology.
#
# Safety guarantees:
# - Deletes ONLY the 4 project namespaces (lrp-h1, lrp-r1, lrp-r2, lrp-h2) and
#   any leftover temporary 'lrp-veth-*' host interfaces.
# - NEVER uses 'ip -all netns delete', 'ip route flush', or 'killall'.
# - NEVER touches host physical interfaces (e.g., wlan0), Docker bridges/veths,
#   host routes, firewall, or host net.ipv4.ip_forward.
# - Fully idempotent (safe to re-run after partial setup or partial cleanup).
# ==============================================================================

set -euo pipefail

NAMESPACES=(lrp-h1 lrp-r1 lrp-r2 lrp-h2)
TEMP_VETHS=(lrp-veth-h1 lrp-veth-r1a lrp-veth-r1b lrp-veth-r2a lrp-veth-r2b lrp-veth-h2)

usage() {
    cat <<'EOF'
Usage: sudo bash network/cleanup.sh

Safely stops any processes running inside lrp-h1/lrp-r1/lrp-r2/lrp-h2, deletes
only those 4 project network namespaces (automatically freeing all in-namespace
routes, IPs, and veth pairs), and removes any leftover 'lrp-veth-*' links.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

# --- Pre-flight checks --------------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/cleanup.sh must be run with root privileges." >&2
    exit 1
fi

for cmd in ip awk grep; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found." >&2
        exit 1
    fi
done

# --- Step 1: Gracefully stop any processes running inside project namespaces --
echo "[1/3] Checking for active processes inside project namespaces..."
for ns in "${NAMESPACES[@]}"; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        pids="$(ip netns pids "$ns" || true)"
        if [[ -n "$pids" ]]; then
            echo "  Stopping PIDs in $ns: $pids"
            # shellcheck disable=SC2086
            kill -TERM $pids || true
        fi
    fi
done

# --- Step 2: Delete only the 4 project network namespaces ---------------------
echo "[2/3] Deleting project network namespaces..."
for ns in "${NAMESPACES[@]}"; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        ip netns del "$ns"
        echo "  Deleted namespace: $ns"
    else
        echo "  Namespace $ns not present (skipped)"
    fi
done

# --- Step 3: Remove any leftover temporary lrp-veth-* links on host -----------
echo "[3/3] Checking for leftover temporary 'lrp-veth-*' links on host..."
for iface in "${TEMP_VETHS[@]}"; do
    if ip link show dev "$iface" >/dev/null 2>&1; then
        ip link del dev "$iface"
        echo "  Deleted leftover host veth: $iface"
    fi
done

echo ""
echo "Cleanup completed. Host network configuration and non-project resources were not modified."
echo "Remaining namespaces (if any):"
ip netns list || true
