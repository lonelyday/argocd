#!/bin/sh
# MOCK UPGRADE for the e2e fixture. It replaces upgrade.sh from PR #6159 and does NOT touch any CugaAgent.
# To force a failure of this stage without a git push:
#   kubectl -n agent-service-broker patch cm tenant0-upgrade-status-cuga --type merge -p '{"data":{"mockUpgrade":"fail"}}'
# Remove the key again with: ... -p '{"data":{"mockUpgrade":null}}'
set -eu
. "${SCRIPT_DIR:-/scripts}/common.sh"
sleep 15
MODE="$(kubectl -n "$NS" get cm "$STATUS_CM" -o jsonpath='{.data.mockUpgrade}' 2>/dev/null || true)"
if [ "$MODE" = fail ]; then
  finish failed "mock upgrade: forced failure (data.mockUpgrade=fail in $STATUS_CM)."
fi
finish passed "mock upgrade: no agent was changed."
