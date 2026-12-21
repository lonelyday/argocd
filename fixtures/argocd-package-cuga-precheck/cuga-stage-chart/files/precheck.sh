#!/bin/sh
# PRECHECK. Read-only on the CugaAgent records. Fails before any change if the upgrade could not hold.
set -eu
. "${SCRIPT_DIR:-/scripts}/common.sh"
load_broker
if [ -z "${TARGET:-}" ]; then TARGET="$BROKER_TAG"; fi
[ -n "$TARGET" ] || finish failed "No target tag. targetImageTag is empty and the broker Deployment in $NS has no CUGA_AGENT_IMAGE_TAG."
# The broker, with auto-upgrade on, moves every agent to its own tag and would undo a different target.
if [ "$AUTO" = "true" ] && [ "$BROKER_TAG" != "$TARGET" ]; then
  finish failed "Broker auto-upgrade is on and its tag is '$BROKER_TAG', not '$TARGET'. The broker would undo the change. Turn auto-upgrade off first."
fi
AGENTS="$(oc -n "$NS" get cugaagents.cuga.ibm.com -o json)" ||
  finish failed "Cannot list CugaAgent records in namespace $NS."
TOTAL="$(printf '%s' "$AGENTS" | jq '.items | length')"
[ "$TOTAL" -gt 0 ] || finish failed "No CugaAgent records in namespace $NS. Nothing to upgrade."
ROWS="$(list_rows "$AGENTS")"
FOUND=0; PINNED=0
while IFS="$(printf '\t')" read -r name p c img; do
  [ -n "$name" ] || continue
  FOUND=$((FOUND+1))
  case "$img" in *@*) PINNED=$((PINNED+1));; esac
done <<EOT
$ROWS
EOT
[ "$FOUND" -gt 0 ] || finish failed "$TOTAL records found but none has a Deployment patch with a container named cuga."
ensure_status_cm || finish failed "Cannot create the status ConfigMap $STATUS_CM."
finish passed "$FOUND agents, $PINNED digest-pinned (will be skipped). Target tag $TARGET."
