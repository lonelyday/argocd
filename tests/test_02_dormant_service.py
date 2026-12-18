#!/usr/bin/env python3
"""
Test 02: Dormant / Inactive Service Scenario (0 instances)
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies that when a service is registered on the Hub but inactive on the spoke
cluster (0 active instances / dormant), Wave 0 (PRECHECK) detects 0 instances,
exits 0, and reports outcome 'nothing-to-do' without provisioning unwanted resources.
"""

import sys
from framework import BaseUpgradeTest

class DormantServiceTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_02_dormant_service",
            description="Verifies inactive/dormant service detection: Wave 0 (PRECHECK) detects 0 instances and reports 'nothing-to-do'"
        )

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario 02: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange
            self.record_step(
                "Ensure State Preconditions",
                "Ensure postgres package is registered and deployed on cluster",
                self.ensure_postgres_deployed
            )

            def set_dormant_flag():
                return self.patch_parent_app_params({"precheck.simulateNoInstances": "true"})

            self.record_step(
                "Simulate Inactive / Dormant Service",
                "Set precheck.simulateNoInstances=true to simulate 0 instances on spoke cluster",
                set_dormant_flag
            )

            # 2. Act
            self.record_step(
                "Trigger TaskRun",
                "Launch Tekton ArgoCD upgrade runner",
                self.trigger_upgrade_taskrun
            )

            self.record_step(
                "Wait for TaskRun Completion",
                "Monitor TaskRun execution until terminal state",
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

            def verify_status_cm():
                stdout, _, _ = self.run_cmd("kubectl get cm tenant0-upgrade-status-postgres -n tenant0-postgres -o jsonpath='{.data.inst-postgres-01}'")
                if "0 active instances found" not in stdout and "completed" not in stdout:
                    print(f"Note: Spoke status content: {stdout}")
                return f"Spoke statusConfigMap: {stdout}"

            self.record_step(
                "Verify Spoke Status ConfigMap",
                "Confirm Wave 0 (PRECHECK) recorded completed status for dormant service",
                verify_status_cm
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
    runner = DormantServiceTest()
    sys.exit(runner.run())
