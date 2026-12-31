# Helpers shared by precheck.sh, upgrade.sh and health.sh. Sourced, not run.
# Inputs from the environment: NS (namespace of the CugaAgent records), TARGET (target tag, may be empty),
# STAGE (precheck, upgrade or health). TERMINATION_LOG defaults to /dev/termination-log.
STATUS_CM=tenant0-upgrade-status-cuga

# finish <outcome> <message>. Prints the result, keeps it as the pod termination message and exits.
# outcome failed exits 1, so the hook Job fails and the Application sync fails. Anything else exits 0.
finish() {
  printf '%s: %s\n' "$1" "$2"
  printf '%s: %s' "$1" "$2" | cut -c1-512 > "${TERMINATION_LOG:-/dev/termination-log}" 2>/dev/null || true
  if [ "$1" = failed ]; then exit 1; fi
  exit 0
}

broker_env() {
  printf '%s' "$BROKER" | jq -r --arg n "$1" \
    '.spec.template.spec.containers[]? | select(.name=="broker") | .env[]? | select(.name==$n) | .value // empty'
}

load_broker() {
  BROKER="$(kubectl -n "$NS" get deploy agent-service-broker-deployment -o json 2>/dev/null || true)"
  BROKER_TAG="$(broker_env CUGA_AGENT_IMAGE_TAG)"
  AUTO="$(broker_env AGENT_AUTO_UPGRADE_ENABLED)"
}

# One row per cuga container in a Deployment patch (or '-' if no matching container): name, patch index, container index, image.
list_rows() {
  printf '%s' "$1" | jq -r '.items[] | .metadata.name as $n | [((.spec.patches // []) | to_entries[] | select(.value.kind=="Deployment") | .key as $p | (.value.spec.template.spec.containers // []) | to_entries[] | select(.value.name=="cuga") | [$n, ($p|tostring), (.key|tostring), (.value.image // "")])] | if length > 0 then .[] else [[$n, "-", "-", "-"]][] end | @tsv'
}

ensure_status_cm() {
  kubectl -n "$NS" get cm "$STATUS_CM" >/dev/null 2>&1 ||
    kubectl -n "$NS" create configmap "$STATUS_CM" >/dev/null 2>&1 ||
    kubectl -n "$NS" get cm "$STATUS_CM" >/dev/null
}

save_target() {
  ensure_status_cm || return 1
  cm_patch=$(jq -cn --arg target "$1" '{data:{targetTag:$target}}') || return 1
  kubectl -n "$NS" patch cm "$STATUS_CM" --type=merge -p "$cm_patch" >/dev/null
}

load_persisted_target() {
  kubectl -n "$NS" get cm "$STATUS_CM" -o json 2>/dev/null | jq -r '.data.targetTag // empty' 2>/dev/null || true
}

# report_status <agent> <in-progress|completed|failed> <message>. Merge-patches only this agent's key.
report_status() {
  ensure_status_cm || return 1
  cm_patch=$(jq -cn --arg id "$1" --arg state "$2" --arg msg "$3" \
    --arg stage "$STAGE" --arg now "$(date -u +%FT%TZ)" \
    '{data:{($id):({stage:($stage|ascii_upcase),status:$state,message:$msg,lastTransitionTime:$now}|tojson)}}') || return 1
  kubectl -n "$NS" patch cm "$STATUS_CM" --type=merge -p "$cm_patch" >/dev/null
}

# tag_of <image>: the tag, "latest" when there is none, empty for a digest-pinned image.
tag_of() {
  case "$1" in
    *@*) printf '%s' "" ;;
    *) t="${1##*:}"
       if [ "$t" = "$1" ]; then printf '%s' latest
       else case "$t" in */*) printf '%s' latest ;; *) printf '%s' "$t" ;; esac; fi ;;
  esac
}

with_tag() {
  t="${1##*:}"
  if [ "$t" = "$1" ]; then printf '%s:%s' "$1" "$2"
  else case "$t" in */*) printf '%s:%s' "$1" "$2" ;; *) printf '%s:%s' "${1%:*}" "$2" ;; esac; fi
}
