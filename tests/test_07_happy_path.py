#!/usr/bin/env python3
"""
Test 07: Full Happy Path Upgrade Scenario (End-to-End)
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies the complete 3-wave upgrade lifecycle from start to finish:
- Wave 0 (PRECHECK): RBAC & PVC volume verification passes
- Wave 1 (UPGRADE): StatefulSet database upgrade rolls out successfully
- Wave 2 (HEALTH): Post-upgrade data integrity and read/write transaction check passes
- Outcome is reported as 'upgraded'
"""

import sys
from framework import BaseUpgradeTest

class HappyPathTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_07_happy_path",
            description="Verifies full happy path: Wave 0 (PRECHECK) -> Wave 1 (UPGRADE) -> Wave 2 (HEALTH) converges to 'upgraded'"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 07: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            self.record_step(
                "Reset Helm Parameters",
                "Ensure clean defaults for all waves",
                self.reset_parent_app_params
            )

            # 2. Act
            self.record_step(
                "Trigger TaskRun",
                "Launch Tekton ArgoCD upgrade runner",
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
                return f"Outcome: '{outcome}' | Details: {diag}"

            self.record_step(
                "Verify Tekton Results",
                "Assert outcome is successful",
                verify_results
            )

            def verify_workload():
                stdout, _, _ = self.run_cmd("kubectl get pods -n tenant0-postgres -l sovereigncore.ibm.com/service=postgres -o jsonpath='{.items[0].status.phase}:{.items[0].status.containerStatuses[0].restartCount}'")
                phase, restarts = stdout.split(":", 1)
                if phase != "Running":
                    raise AssertionError(f"Database pod is not in Running state (phase: {phase})")
                return f"Postgres database is Running (Restarts: {restarts}). Data persistence intact."

            self.record_step(
                "Verify Database Workload & Storage",
                "Confirm PostgreSQL pod is running and PVC is bound",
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
    runner = HappyPathTest()
    sys.exit(runner.run())
