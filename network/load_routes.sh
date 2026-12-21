#!/usr/bin/env bash
# ==============================================================================
# network/load_routes.sh
#
# Pre-check lrp-r1 state, ensure a clean baseline snapshot exists, batch-load
# 10,000 IPv4 routes tagged with 'proto 100' via 'ip -batch' (route add only),
# and verify 100% set equality against the CSV.
#
# Safety guarantees:
# - Never uses 'route replace' or 'ip route flush'.
# - Refuses to load if 'proto 100' is already used by any route in lrp-r1.
# - On partial ip -batch failure, stops immediately, reports the exact number
#   and sample of partially added routes, and prints safe recovery commands.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ROUTER_NS="lrp-r1"
ROUTE_PROTO="100"
EXPECTED_IFACE="eth1"
EXPECTED_SUBNET="10.0.0.0/30"
ADD_BATCH="${REPO_ROOT}/data/routes_lrp_r1_add.batch"
CSV_FILE="${REPO_ROOT}/data/routes_lrp_r1.csv"
SNAPSHOT_TXT="${REPO_ROOT}/data/lrp_r1_routes_before.txt"
SNAPSHOT_JSON="${REPO_ROOT}/data/lrp_r1_routes_before.json"
SKIP_VERIFY=0

usage() {
    cat <<'EOF'
Usage: sudo bash network/load_routes.sh [options]

Options:
  --netns <name>         Target router namespace (default: lrp-r1)
  --proto <id>           Protocol ID tag for loaded routes (default: 100)
  --batch <path>         iproute2 add-batch file (default: data/routes_lrp_r1_add.batch)
  --csv <path>           Source CSV for post-load verification (default: data/routes_lrp_r1.csv)
  --snapshot-txt <path>  Baseline TXT snapshot path (default: data/lrp_r1_routes_before.txt)
  --snapshot-json <path> Baseline JSON snapshot path (default: data/lrp_r1_routes_before.json)
  --skip-verify          Skip running network/verify_routes.py after loading
  -h, --help             Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --netns)         ROUTER_NS="$2"; shift 2 ;;
        --proto)         ROUTE_PROTO="$2"; shift 2 ;;
        --batch)         ADD_BATCH="$2"; shift 2 ;;
        --csv)           CSV_FILE="$2"; shift 2 ;;
        --snapshot-txt)  SNAPSHOT_TXT="$2"; shift 2 ;;
        --snapshot-json) SNAPSHOT_JSON="$2"; shift 2 ;;
        --skip-verify)   SKIP_VERIFY=1; shift ;;
        -h|--help)       usage; exit 0 ;;
        *) echo "Error: unknown argument '$1'" >&2; usage; exit 1 ;;
    esac
done

# --- Pre-flight safety checks -------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/load_routes.sh must be run with root privileges." >&2
    exit 1
fi

for cmd in ip python3 awk grep wc head; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found." >&2
        exit 1
    fi
done

if ! ip netns list | awk '{print $1}' | grep -Fxq "$ROUTER_NS"; then
    echo "Error: namespace '$ROUTER_NS' does not exist. Run 'sudo bash network/setup.sh' first." >&2
    exit 1
fi

if ! ip netns exec "$ROUTER_NS" ip -br link show dev "$EXPECTED_IFACE" 2>/dev/null | grep -qw "UP"; then
    echo "Error: interface '$EXPECTED_IFACE' in '$ROUTER_NS' is missing or not UP." >&2
    exit 1
fi

if ! ip netns exec "$ROUTER_NS" ip -4 route show "$EXPECTED_SUBNET" | grep -q "$EXPECTED_SUBNET"; then
    echo "Error: expected transit subnet '$EXPECTED_SUBNET' not found in '$ROUTER_NS'." >&2
    exit 1
fi

# Requirement: confirm proto 100 is not used by any existing route in lrp-r1
existing_proto="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
if [[ "$existing_proto" -ne 0 ]]; then
    echo "Error: '$ROUTER_NS' already has $existing_proto routes with 'proto $ROUTE_PROTO'." >&2
    echo "Aborting. Run 'sudo bash network/unload_routes.sh' first if you want to reload cleanly." >&2
    exit 1
fi

if [[ ! -s "$ADD_BATCH" ]]; then
    echo "Error: add-batch file '$ADD_BATCH' does not exist or is empty." >&2
    echo "Generate it first with: python3 network/prepare_routes.py" >&2
    exit 1
fi

# Enforce safety policy: batch file must contain ONLY 'route add ... proto <id>' lines
if grep -Eq 'route[[:space:]]+(replace|flush|del)' "$ADD_BATCH"; then
    echo "Error: forbidden operation (replace/flush/del) found in '$ADD_BATCH'. Aborting." >&2
    exit 1
fi

bad_lines="$(grep -Evc "^route add .+ proto ${ROUTE_PROTO}$" "$ADD_BATCH" || true)"
if [[ "$bad_lines" -ne 0 ]]; then
    echo "Error: '$ADD_BATCH' has $bad_lines line(s) not matching 'route add ... proto $ROUTE_PROTO'. Aborting." >&2
    exit 1
fi

# Save baseline snapshot automatically only if not yet present (never overwrite existing baseline)
if [[ ! -e "$SNAPSHOT_TXT" && ! -e "$SNAPSHOT_JSON" ]]; then
    echo "[1/3] Capturing baseline routing table snapshot before loading..."
    bash "$SCRIPT_DIR/backup_routes.sh" \
        --netns "$ROUTER_NS" \
        --proto "$ROUTE_PROTO" \
        --txt "$SNAPSHOT_TXT" \
        --json "$SNAPSHOT_JSON"
else
    echo "[1/3] Existing baseline snapshot preserved ($SNAPSHOT_TXT)."
fi

# --- Batch-load routes via iproute2 (single Netlink session) ------------------
expected_lines="$(wc -l < "$ADD_BATCH")"
echo "[2/3] Loading $expected_lines routes into '$ROUTER_NS' via ip -batch (proto $ROUTE_PROTO)..."

set +e
time ip netns exec "$ROUTER_NS" ip -batch "$ADD_BATCH"
batch_rc=$?
set -e

if [[ "$batch_rc" -ne 0 ]]; then
    partial_count="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
    echo "" >&2
    echo "ERROR: ip -batch failed mid-way with exit code $batch_rc." >&2
    echo "Partially loaded 'proto $ROUTE_PROTO' routes currently in '$ROUTER_NS': $partial_count / $expected_lines" >&2
    if [[ "$partial_count" -gt 0 ]]; then
        echo "First 20 partially loaded routes:" >&2
        ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | head -n 20 >&2
    fi
    echo "" >&2
    echo "To inspect all partially added routes:" >&2
    echo "  sudo ip netns exec $ROUTER_NS ip -4 route show proto $ROUTE_PROTO" >&2
    echo "To cleanly roll back ONLY the partially added proto $ROUTE_PROTO routes:" >&2
    echo "  sudo bash network/unload_routes.sh --netns $ROUTER_NS --proto $ROUTE_PROTO --from-kernel" >&2
    exit "$batch_rc"
fi

# --- Post-load count and exact set verification -------------------------------
total_routes="$(ip netns exec "$ROUTER_NS" ip -4 route show | wc -l)"
loaded_proto="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
echo "[3/3] Load finished. Total IPv4 routes in '$ROUTER_NS': $total_routes (proto $ROUTE_PROTO: $loaded_proto)."
echo "--- Original routes still intact ---"
ip netns exec "$ROUTER_NS" ip -4 route show proto kernel
ip netns exec "$ROUTER_NS" ip -4 route show proto boot

if [[ "$SKIP_VERIFY" -eq 0 && -f "$CSV_FILE" ]]; then
    echo "--- Running exact CSV vs kernel set verification ---"
    python3 "$SCRIPT_DIR/verify_routes.py" \
        --netns "$ROUTER_NS" \
        --csv "$CSV_FILE" \
        --proto "$ROUTE_PROTO"
fi
