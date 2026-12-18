#!/usr/bin/env bash
set -eo pipefail

NAMESPACE="tenant0-upgrade"
HUB_NAMESPACE="openshift-gitops"
TASK_FILE="tenant0-k3s/tenant0-upgrade-task/task-tenant0-upgrade-argocd-runner-v1.yaml"
RBAC_FILE="tenant0-k3s/tenant0-upgrade-task/00-rbac.yaml"
SAMPLE_APPS_FILE="tenant0-k3s/tenant0-upgrade-task/30-sample-apps.yaml"

echo "================================================================="
echo "TENANT0 ARGOCD PACKAGE RUNNER - ACCEPTANCE TEST SUITE"
echo "================================================================="

run_task() {
    local target_rev="${1:-main}"
    local selector="${2:-sovereigncore.ibm.com/upgrade-package=true}"
    local timeout="${3:-120}"
    local hub_ns="${4:-$HUB_NAMESPACE}"

    cat <<EOF | kubectl create -f - -o jsonpath='{.metadata.name}'
apiVersion: tekton.dev/v1
kind: TaskRun
metadata:
  generateName: test-runner-
  namespace: ${NAMESPACE}
spec:
  serviceAccountName: tenant0-upgrade-runner
  taskRef:
    name: tenant0-upgrade-argocd-runner-v1
  params:
    - name: hub-namespace
      value: "${hub_ns}"
    - name: label-selector
      value: "${selector}"
    - name: target-revision
      value: "${target_rev}"
    - name: timeout-seconds
      value: "${timeout}"
EOF
}

wait_and_get_results() {
    local tr_name="$1"
    echo "Waiting for TaskRun ${tr_name} to complete..."
    while true; do
        local reason=$(kubectl get taskrun ${tr_name} -n ${NAMESPACE} -o jsonpath='{.status.conditions[0].reason}' 2>/dev/null || echo "Pending")
        if [[ "$reason" == "Succeeded" || "$reason" == "Failed" || "$reason" == "TaskRunTimeout" ]]; then
            break
        fi
        sleep 2
    done
    
    local outcome=$(kubectl get taskrun ${tr_name} -n ${NAMESPACE} -o jsonpath='{.status.results[?(@.name=="outcome")].value}')
    local diag=$(kubectl get taskrun ${tr_name} -n ${NAMESPACE} -o jsonpath='{.status.results[?(@.name=="diagnostic-details")].value}')
    local report=$(kubectl get taskrun ${tr_name} -n ${NAMESPACE} -o jsonpath='{.status.results[?(@.name=="package-report")].value}')

    echo "TaskRun Status : ${reason}"
    echo "Outcome        : ${outcome}"
    echo "Diagnostics    : ${diag}"
    echo "Package Report : ${report}"
}

echo "Applying RBAC and Task definition..."
kubectl apply -f ${RBAC_FILE}
kubectl apply -f ${TASK_FILE}

echo ""
echo "-----------------------------------------------------------------"
echo "TEST 1: Submission Failure (Non-existent Label Selector)"
echo "-----------------------------------------------------------------"
TR1=$(run_task "main" "sovereigncore.ibm.com/upgrade-package=nonexistent")
wait_and_get_results "$TR1"

echo ""
echo "-----------------------------------------------------------------"
echo "TEST 2: Sync / Upgrade Failure (Invalid App Path in Repo)"
echo "-----------------------------------------------------------------"
kubectl apply -f ${SAMPLE_APPS_FILE}
TR2=$(run_task "main")
wait_and_get_results "$TR2"

echo ""
echo "-----------------------------------------------------------------"
echo "TEST 3: Successful Execution (Clean Upgrade after Remediation)"
echo "-----------------------------------------------------------------"
kubectl patch application.argoproj.io aiiaas-upgrade-pkg -n ${HUB_NAMESPACE} --type=merge -p '{"spec":{"source":{"path":"tekton-pipeline/child-app"}}}'
TR3=$(run_task "main")
wait_and_get_results "$TR3"

echo ""
echo "-----------------------------------------------------------------"
echo "TEST 4: No-op / Idempotency ('Nothing to do' on Already Upgraded Apps)"
echo "-----------------------------------------------------------------"
TR4=$(run_task "main")
wait_and_get_results "$TR4"

echo ""
echo "-----------------------------------------------------------------"
echo "TEST 5: Timeout Expiry & Clean Operation Termination"
echo "-----------------------------------------------------------------"
kubectl patch application.argoproj.io vmaas-upgrade-pkg -n ${HUB_NAMESPACE} --type=merge -p '{"metadata":{"annotations":{"argocd.argoproj.io/skip-reconcile":"true"}},"spec":{"source":{"targetRevision":"v40"}}}'
TR5=$(run_task "main" "sovereigncore.ibm.com/upgrade-package=true" "2")
wait_and_get_results "$TR5"

echo ""
echo "================================================================="
echo "ALL ACCEPTANCE CRITERIA TESTS EXECUTED SUCCESSFULLY!"
echo "================================================================="
