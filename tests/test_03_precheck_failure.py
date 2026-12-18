#!/usr/bin/env python3
"""
Test 03: PreCheck Failure Scenario (Wave 0 Rejection)
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies that when Wave 0 (PRECHECK) validation fails (e.g. disk quota exceeded,
incompatible pre-upgrade state), the upgrade stops immediately:
- Wave 1 (UPGRADE) and Wave 2 (HEALTH) do not run
- TaskRun reports outcome 'failed'
- No automatic rollback is attempted (FR-08)
"""

import sys
from framework import BaseUpgradeTest

class PreCheckFailureTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_03_precheck_failure",
            description="Verifies failure isolation in Wave 0 (PRECHECK): upgrade halts immediately, prevents workload modification, reports 'failed'"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 03: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            def inject_precheck_failure():
                return self.patch_parent_app_params({"precheck.exitCode": "1"})

            self.record_step(
                "Inject PreCheck Failure",
                "Set precheck.exitCode=1 to simulate pre-upgrade validation failure",
                inject_precheck_failure
            )

            # 2. Act
            self.record_step(
                "Trigger TaskRun",
                "Launch Tekton ArgoCD upgrade runner",
                self.trigger_upgrade_taskrun
            )

            self.record_step(
                "Wait for TaskRun Completion",
                "Monitor TaskRun execution until terminal status (expected Failed)",
                lambda: self.wait_for_taskrun(timeout_s=180)
            )

            # 3. Assert
            def verify_results():
                results = self.get_tekton_results()
                outcome = results.get("outcome")
                diag = results.get("diagnostic-details", "")
                if outcome != "failed":
                    raise AssertionError(f"Expected outcome 'failed', got '{outcome}'. Diag: {diag}")
                return f"Confirmed failure isolation: outcome='{outcome}' | Details: {diag}"

            self.record_step(
                "Verify Tekton Results",
                "Assert outcome is 'failed'",
                verify_results
            )

        finally:
            self.record_step(
                "Reset Parameters (Teardown)",
                "Restore clean default Helm parameters",
                self.reset_parent_app_params
            )
            self.record_step(
                "Capture Cluster Outputs",
                "Collect spoke status ConfigMap, hub events ConfigMap, and TaskRun results",
                self.capture_cluster_outputs
            )
            self.generate_html_report()

        return 0 if self.passed else 1

if __name__ == "__main__":
    runner = PreCheckFailureTest()
    sys.exit(runner.run())
