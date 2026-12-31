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
ensure_status_cm || finish failed "Cannot create the status ConfigMap $STATUS_CM."
save_target "$TARGET" || finish failed "Cannot record target tag in status ConfigMap."
AGENTS="$(kubectl -n "$NS" get cugaagents.cuga.ibm.com -o json)" ||
  finish failed "Cannot list CugaAgent records in namespace $NS."
TOTAL="$(printf '%s' "$AGENTS" | jq '.items | length')"
if [ "$TOTAL" -eq 0 ]; then
  finish passed "0 agents found in namespace $NS (nothing to upgrade). Target tag $TARGET."
fi
ROWS="$(list_rows "$AGENTS")"
FOUND=0; PINNED=0; UNMATCHED=0
while IFS="$(printf '\t')" read -r name p c img; do
  [ -n "$name" ] || continue
  if [ "$p" = "-" ]; then
    UNMATCHED=$((UNMATCHED+1))
    report_status "$name" completed "No cuga container found in Deployment patch, skipped" || echo "Progress unavailable" >&2
    continue
  fi
  FOUND=$((FOUND+1))
  case "$img" in *@*) PINNED=$((PINNED+1));; esac
done <<EOT
$ROWS
EOT
finish passed "$FOUND agents eligible, $PINNED digest-pinned (will be skipped), $UNMATCHED unmatched. Target tag $TARGET."
