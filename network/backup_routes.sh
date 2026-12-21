#!/usr/bin/env bash
# ==============================================================================
# network/backup_routes.sh
#
# Save a pre-load baseline snapshot (TXT + JSON) of lrp-r1's IPv4 routing table
# before injecting the 10,000 LPM prefixes.
#
# Safety guarantees:
# - Refuses to run if proto 100 routes are already loaded in lrp-r1 (prevents
#   overwriting the clean baseline snapshot with an integrated routing table).
# - Refuses to overwrite existing snapshot files unless --force is given (and
#   even with --force, still refuses if proto 100 routes are present).
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ROUTER_NS="lrp-r1"
ROUTE_PROTO="100"
TXT_OUT="${REPO_ROOT}/data/lrp_r1_routes_before.txt"
JSON_OUT="${REPO_ROOT}/data/lrp_r1_routes_before.json"
FORCE=0

usage() {
    cat <<'EOF'
Usage: sudo bash network/backup_routes.sh [options]

Options:
  --netns <name>   Router namespace to snapshot (default: lrp-r1)
  --proto <id>     Integrated LPM route protocol ID that must be absent (default: 100)
  --txt <path>     Output TXT snapshot path (default: data/lrp_r1_routes_before.txt)
  --json <path>    Output JSON snapshot path (default: data/lrp_r1_routes_before.json)
  --force          Allow overwriting an existing snapshot ONLY if proto <id> count is 0
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --netns) ROUTER_NS="$2"; shift 2 ;;
        --proto) ROUTE_PROTO="$2"; shift 2 ;;
        --txt)   TXT_OUT="$2"; shift 2 ;;
        --json)  JSON_OUT="$2"; shift 2 ;;
        --force) FORCE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Error: unknown argument '$1'" >&2; usage; exit 1 ;;
    esac
done

# --- Pre-flight safety checks -------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
    echo "Error: network/backup_routes.sh must be run with root privileges." >&2
    exit 1
fi

for cmd in ip awk grep wc; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: required command '$cmd' not found." >&2
        exit 1
    fi
done

if ! ip netns list | awk '{print $1}' | grep -Fxq "$ROUTER_NS"; then
    echo "Error: network namespace '$ROUTER_NS' does not exist. Run network/setup.sh first." >&2
    exit 1
fi

# Never overwrite baseline snapshot with an already-integrated routing table
proto_count="$(ip netns exec "$ROUTER_NS" ip -4 route show proto "$ROUTE_PROTO" | wc -l)"
if [[ "$proto_count" -ne 0 ]]; then
    echo "Error: refusing to save baseline snapshot because '$ROUTER_NS' already has $proto_count 'proto $ROUTE_PROTO' routes." >&2
    echo "Run 'sudo bash network/unload_routes.sh' first so only baseline routes remain." >&2
    exit 1
fi

if [[ "$FORCE" -ne 1 ]] && { [[ -e "$TXT_OUT" ]] || [[ -e "$JSON_OUT" ]]; }; then
    echo "Error: snapshot file(s) already exist ($TXT_OUT / $JSON_OUT)." >&2
    echo "Refusing to overwrite original baseline snapshot. Pass --force if you intentionally want to recapture a clean baseline." >&2
    exit 1
fi

# --- Capture TXT and JSON snapshots -------------------------------------------
mkdir -p "$(dirname "$TXT_OUT")" "$(dirname "$JSON_OUT")"
ip netns exec "$ROUTER_NS" ip -4 route show > "$TXT_OUT"
ip netns exec "$ROUTER_NS" ip -j -4 route show > "$JSON_OUT"

route_count="$(wc -l < "$TXT_OUT")"
echo "Saved baseline routing table snapshot of '$ROUTER_NS' ($route_count routes):"
echo "  TXT  : $TXT_OUT"
echo "  JSON : $JSON_OUT"
echo "--- Baseline routes ---"
cat "$TXT_OUT"
