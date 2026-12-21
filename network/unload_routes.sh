#!/usr/bin/env bash
# ==============================================================================
# network/unload_routes.sh
#
# Selective rollback: remove ONLY the 10,000 LPM routes tagged with 'proto 100'
# from lrp-r1 while preserving the 4 namespaces, 3 subnets, and 3 baseline
# routes. Then verify restoration against the saved pre-load snapshot.
#
# Safety guarantees:
# - NEVER uses 'ip route flush'.
# - Idempotent via 'ip -force -batch' (safe to re-run or recover from a
#   partial ip -batch failure).
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ROUTER_NS="lrp-r1"
ROUTE_PROTO="100"
DEL_BATCH="${REPO_ROOT}/data/routes_lrp_r1_del.batch"
SNAPSHOT_TXT="${REPO_ROOT}/data/lrp_r1_routes_before.txt"
FROM_KERNEL=0

usage() {
    cat <<'EOF'
Usage: sudo bash network/unload_routes.sh [options]

Options:
  --netns <name>        Target router namespace (default: lrp-r1)
  --proto <id>          Protocol ID tag to selectively remove (default: 100)
  --del-batch <path>    iproute2 del-batch file (default: data/routes_lrp_r1_del.batch)
  --snapshot-txt <path> Baseline TXT snapshot to verify against (default: data/lrp_r1_routes_before.txt)
  --from-kernel         Delete directly from 'ip -4 route show proto <id>' (useful if del-batch is absent)
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --netns)        ROUTER_NS="$2"; shift 2 ;;
        --proto)        ROUTE_PROTO="$2"; shift 2 ;;
        --del-batch)    DEL_BATCH="$2"; shift 2 ;;
        --snapshot-txt) SNAPSHOT_TXT="$2"; shift 2 ;;
        --from-kernel)  FROM_KERNEL=1; shift ;;
        -h|--help)      usage; exit 0 ;;
        *) echo "Error: unknown argument '$1'" >&2; usage; exit 1 ;;
    esac
done

# --- Pre-flight checks --------------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/unload_routes.sh must be run with root privileges." >&2
    exit 1
fi

for cmd in ip awk grep wc diff; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found." >&2
        exit 1
    fi
done

if ! ip netns list | awk '{print $1}' | grep -Fxq "$ROUTER_NS"; then
    echo "Error: namespace '$ROUTER_NS' does not exist." >&2
    exit 1
fi

before_proto="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
echo "Found $before_proto 'proto $ROUTE_PROTO' route(s) in '$ROUTER_NS' before unload."

# --- Selective removal (never using ip route flush) ---------------------------
if [[ "$before_proto" -eq 0 ]]; then
    echo "No 'proto $ROUTE_PROTO' routes to remove."
elif [[ "$FROM_KERNEL" -eq 0 && -s "$DEL_BATCH" ]]; then
    # Verify del-batch only contains 'route del ... proto <id>'
    if grep -Eq 'route[[:space:]]+(flush|replace|add)' "$DEL_BATCH"; then
        echo "Error: forbidden operation (flush/replace/add) found in '$DEL_BATCH'. Aborting." >&2
        exit 1
    fi
    bad_lines="$(grep -Evc "^route del .+ proto ${ROUTE_PROTO}$" "$DEL_BATCH" || true)"
    if [[ "$bad_lines" -ne 0 ]]; then
        echo "Error: '$DEL_BATCH' has $bad_lines line(s) not matching 'route del ... proto $ROUTE_PROTO'. Aborting." >&2
        exit 1
    fi

    echo "Removing 'proto $ROUTE_PROTO' routes via ip -force -batch '$DEL_BATCH'..."
    ip netns exec "$ROUTER_NS" ip -force -batch "$DEL_BATCH"
else
    echo "Removing 'proto $ROUTE_PROTO' routes dynamically via kernel filter (no ip route flush)..."
    # Note: 'ip route show proto <id>' omits 'proto <id>' in its output, so we re-append it.
    ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" \
        | awk -v p="$ROUTE_PROTO" '{print "route del " $0 " proto " p}' \
        | ip netns exec "$ROUTER_NS" ip -force -batch -
fi

# --- Post-unload verification -------------------------------------------------
after_proto="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
total_after="$(ip netns exec "$ROUTER_NS" ip -4 route show | wc -l)"
echo "Remaining 'proto $ROUTE_PROTO' routes: $after_proto | Total IPv4 routes in '$ROUTER_NS': $total_after"

if [[ "$after_proto" -ne 0 ]]; then
    echo "Warning: $after_proto 'proto $ROUTE_PROTO' route(s) still remain (not listed in $DEL_BATCH)." >&2
    echo "Run with --from-kernel to clear remaining proto $ROUTE_PROTO entries." >&2
    exit 1
fi

echo "--- Current routing table in '$ROUTER_NS' ---"
ip netns exec "$ROUTER_NS" ip -4 route show

if [[ -f "$SNAPSHOT_TXT" ]]; then
    echo "--- Comparing against baseline snapshot ($SNAPSHOT_TXT) ---"
    if diff -u "$SNAPSHOT_TXT" <(ip netns exec "$ROUTER_NS" ip -4 route show); then
        echo "SNAPSHOT VERIFIED: '$ROUTER_NS' matches pre-load baseline 100%."
    else
        echo "Warning: current routing table differs from '$SNAPSHOT_TXT'." >&2
        exit 1
    fi
else
    echo "Note: baseline snapshot '$SNAPSHOT_TXT' not found; skipped diff check."
fi
