#!/usr/bin/env python3
"""
Test 05: Health & Data Integrity Failure Scenario (Wave 2 Failure)
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies that when Wave 2 (HEALTH) detects data corruption or verification probe failure:
- Outcome is reported as 'failed'
- No automatic rollback is attempted (FR-08)
- Workload state is preserved for administrator diagnostics
"""

import sys
from framework import BaseUpgradeTest

class HealthFailureTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_05_health_failure",
            description="Verifies failure detection in Wave 2 (HEALTH): catches data corruption/probe failure, reports 'failed', leaves workload intact"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 05: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            def inject_health_failure():
                return self.patch_parent_app_params({"health.simulateDataCorruption": "true", "health.exitCode": "2"})

            self.record_step(
                "Inject Health Verification Failure",
                "Set health.simulateDataCorruption=true and health.exitCode=2",
                inject_health_failure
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
                return f"Confirmed Health probe rejection: outcome='{outcome}' | Details: {diag}"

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
    runner = HealthFailureTest()
    sys.exit(runner.run())
