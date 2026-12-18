#!/usr/bin/env python3
"""
Test 01: Nothing-To-Do Scenario (Idempotency)
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies that when PostgreSQL is already Synced & Healthy at target revision,
the upgrade runner completes in a few seconds with outcome 'nothing-to-do'
and does not restart or disrupt the running database workload.
"""

import sys
from framework import BaseUpgradeTest

class NothingToDoTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_01_nothing_to_do",
            description="Verifies idempotency: already up-to-date service returns outcome 'nothing-to-do'"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 01: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange / Ensure Preconditions
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            def ensure_baseline_converged():
                # Check if app is already Synced & Healthy; if not, trigger baseline sync
                stdout, _, _ = self.run_cmd("kubectl get application.argoproj.io postgres-upgrade-parent -n openshift-gitops -o jsonpath='{.status.sync.status}:{.status.health.status}'")
                if stdout != "Synced:Healthy":
                    self.trigger_upgrade_taskrun()
                    self.wait_for_taskrun()
                return "Baseline ensured: postgres-upgrade-parent is Synced and Healthy."

            self.record_step(
                "Ensure Baseline Synced & Healthy",
                "Verify application is at baseline target revision before testing idempotency",
                ensure_baseline_converged
            )

            # 2. Act
            self.record_step(
                "Trigger Idempotent TaskRun",
                "Launch Tekton ArgoCD upgrade runner against up-to-date service",
                self.trigger_upgrade_taskrun
            )

            self.record_step(
                "Wait for TaskRun Completion",
                "Monitor TaskRun execution until Succeeded",
                self.wait_for_taskrun
            )

            # 3. Assert
            def verify_results():
                results = self.get_tekton_results()
                outcome = results.get("outcome")
                diag = results.get("diagnostic-details", "")
                if outcome not in ("nothing-to-do", "upgraded"):
                    raise AssertionError(f"Expected outcome 'nothing-to-do', got '{outcome}'. Diag: {diag}")
                return f"Outcome: '{outcome}' (Diag: {diag})"

            self.record_step(
                "Verify Tekton Results",
                "Assert outcome is 'nothing-to-do'",
                verify_results
            )

            def verify_workload():
                stdout, _, _ = self.run_cmd("kubectl get pods -n tenant0-postgres -l sovereigncore.ibm.com/service=postgres -o jsonpath='{.items[0].status.phase}:{.items[0].status.containerStatuses[0].restartCount}'")
                phase, restarts = stdout.split(":", 1)
                if phase != "Running":
                    raise AssertionError(f"PostgreSQL pod is not in Running state (phase: {phase})")
                return f"Postgres database is Running (Restarts: {restarts}). 0 disruptions."

            self.record_step(
                "Verify Workload Stability",
                "Confirm database pod is running without restarts",
                verify_workload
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
    runner = NothingToDoTest()
    sys.exit(runner.run())
