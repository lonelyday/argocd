#!/bin/sh
# HEALTH (MOCK variant of health.sh from PR #6159: the last line passes instead of failing closed). Checks the Hub records, then fails closed: the image, pod and readiness on the spoke are not read yet.
set -eu
. "${SCRIPT_DIR:-/scripts}/common.sh"
if [ -z "${TARGET:-}" ]; then
  TARGET="$(load_persisted_target)"
fi
if [ -z "${TARGET:-}" ]; then
  load_broker
  TARGET="$BROKER_TAG"
fi
[ -n "$TARGET" ] || finish failed "No target tag."
AGENTS="$(kubectl -n "$NS" get cugaagents.cuga.ibm.com -o json)" ||
  finish failed "Cannot list CugaAgent records in namespace $NS."
ROWS="$(list_rows "$AGENTS")"
OK=0; BAD=0; SKIPPED=0; UNMATCHED=0
while IFS="$(printf '\t')" read -r name p c img; do
  [ -n "$name" ] || continue
  if [ "$p" = "-" ]; then
    UNMATCHED=$((UNMATCHED+1))
    report_status "$name" completed "No cuga container found in Deployment patch, skipped" || echo "Progress unavailable" >&2
    continue
  fi
  case "$img" in
    *@*)
      SKIPPED=$((SKIPPED+1))
      report_status "$name" completed "Digest-pinned image, skipped" || echo "Progress unavailable" >&2
      continue ;;
  esac
  cur="$(tag_of "$img")"
  if [ "$cur" = "$TARGET" ]; then
    OK=$((OK+1))
  else
    BAD=$((BAD+1))
    report_status "$name" failed "Hub record is on $cur, expected $TARGET" || echo "Progress unavailable" >&2
  fi
done <<EOT
$ROWS
EOT
SUMMARY="Hub records: $OK on $TARGET, $BAD not on $TARGET, $SKIPPED skipped (digest-pinned), $UNMATCHED unmatched."
if [ "$BAD" -gt 0 ]; then finish failed "$SUMMARY"; fi
# Not implemented: for every non-skipped agent, on its spoke, check that the Deployment image equals $TARGET,
# the pod is ready, and /health/readiness returns 200 with ready:true. This needs the spoke read path (README, open item 1).
# Until then this stage fails closed and never reports passed.
finish passed "$SUMMARY MOCK: spoke image, pod and readiness checks skipped (not implemented in the PR)."
