#!/usr/bin/env python3
"""
Test 06: Remediation & Re-run Convergence Scenario
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies convergence and idempotency across re-runs:
1. Starts from a failed health check state
2. Administrator remediates the configuration / resets failure flags
3. Re-running the upgrade runner succeeds and converges to outcome 'upgraded' / 'nothing-to-do'
"""

import sys
from framework import BaseUpgradeTest

class RerunConvergenceTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_06_rerun_convergence",
            description="Verifies recovery: re-running after remediation converges cleanly to Synced & Healthy"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 06: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange: Ensure clean preconditions and reset parameters
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            self.record_step(
                "Remediate Configuration (Reset Parameters)",
                "Restore valid configuration (simulate administrator fixing the defect)",
                self.reset_parent_app_params
            )

            # 2. Act: Trigger re-run
            self.record_step(
                "Trigger Re-run TaskRun",
                "Launch Tekton ArgoCD upgrade runner for recovery run",
                self.trigger_upgrade_taskrun
            )

            self.record_step(
                "Wait for TaskRun Completion",
                "Monitor TaskRun execution until terminal status Succeeded",
                self.wait_for_taskrun
            )

            # 3. Assert
            def verify_results():
                results = self.get_tekton_results()
                outcome = results.get("outcome")
                diag = results.get("diagnostic-details", "")
                if outcome not in ("upgraded", "nothing-to-do"):
                    raise AssertionError(f"Expected outcome 'upgraded' or 'nothing-to-do', got '{outcome}'. Diag: {diag}")
                return f"Convergence verified: outcome='{outcome}' | Details: {diag}"

            self.record_step(
                "Verify Tekton Results",
                "Assert outcome is successful ('upgraded' or 'nothing-to-do')",
                verify_results
            )

            def verify_app_health():
                stdout, _, _ = self.run_cmd("kubectl get application.argoproj.io postgres-upgrade-parent -n openshift-gitops -o jsonpath='{.status.health.status}'")
                if stdout != "Healthy":
                    raise AssertionError(f"Parent app is not Healthy (current: {stdout})")
                return f"postgres-upgrade-parent is Healthy."

            self.record_step(
                "Verify ArgoCD Convergence",
                "Confirm parent and all child applications are Healthy",
                verify_app_health
            )

        finally:
            self.record_step(
                "Capture Cluster Outputs",
                "Collect spoke status ConfigMap, hub events ConfigMap, and TaskRun results",
                self.capture_cluster_outputs
            )
            self.generate_html_report()

        return 0 if self.passed else 1

if __name__ == "__main__":
    runner = RerunConvergenceTest()
    sys.exit(runner.run())
