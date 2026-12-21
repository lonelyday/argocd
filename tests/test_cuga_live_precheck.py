#!/usr/bin/env python3
"""
Test: CUGA / AgentaaS Live Precheck Validation
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Verifies the real, read-only precheck provided by the CUGA squad (PR #6159):
- Validates CugaAgent records in namespace 'agent-service-broker'
- Verifies agent-service-broker-deployment version and auto-upgrade flag
- Creates and updates tenant0-upgrade-status-cuga ConfigMap
- Modifies zero agents/workloads (100% Read-Only)
"""

import sys
import os
import json
from framework import BaseUpgradeTest

class CugaPrecheckTest(BaseUpgradeTest):
    def __init__(self):
        super().__init__(
            test_name="test_cuga_live_precheck",
            description="Executes live read-only precheck for CUGA / AgentaaS from PR #6159"
        )
        self.service_name = "cuga"
        self.service_namespace = "agent-service-broker"

    def run(self):
        print(f"================================================================================")
        print(f"Starting Scenario: {self.test_name}")
        print(f"================================================================================")

        try:
            # 1. Arrange: Deploy CUGA precheck package
            def deploy_cuga_package():
                # Clean up any other test packages and applications so runner focuses exclusively on CUGA
                self.run_cmd("kubectl delete cm tenant0-upgrade-package-postgres tenant0-upgrade-package-vmaas tenant0-upgrade-package-agentsaas -n openshift-pipelines --ignore-not-found=true", check=False)
                self.run_cmd("kubectl delete cm tenant0-upgrade-package-postgres tenant0-upgrade-package-vmaas tenant0-upgrade-package-agentsaas -n openshift-gitops --ignore-not-found=true", check=False)
                self.run_cmd("kubectl delete application.argoproj.io postgres-upgrade-parent postgres-upgrade-precheck postgres-upgrade-upgrade postgres-upgrade-health vmaas-upgrade-parent vmaas-upgrade-precheck vmaas-upgrade-upgrade vmaas-upgrade-health -n openshift-gitops --ignore-not-found=true", check=False)
                
                task_file = os.path.join(self.workspace_dir, "tenant0-upgrade-task", "task-tenant0-upgrade-argocd-runner-v1.yaml")
                reg_cm = os.path.join(self.workspace_dir, "fixtures", "argocd-package-cuga-precheck", "00-package-registration-cm.yaml")
                parent_app = os.path.join(self.workspace_dir, "fixtures", "argocd-package-cuga-precheck", "10-parent-app.yaml")
                self.run_cmd(f"kubectl apply -f {task_file}")
                self.run_cmd(f"kubectl apply -f {reg_cm}")
                self.run_cmd(f"kubectl apply -f {parent_app}")
                # Clean any old test TaskRuns
                self.run_cmd("kubectl delete taskrun -n openshift-pipelines -l tekton.dev/task=tenant0-upgrade-argocd-runner-v1 --grace-period=0 --force --ignore-not-found=true", check=False)
                return "CUGA package registration ConfigMap and parent App-of-Apps applied."

            self.record_step(
                "Deploy CUGA Precheck Package",
                "Apply registration ConfigMap and parent Application pointing to CUGA precheck",
                deploy_cuga_package
            )

            # 2. Act: Trigger TaskRun for CUGA
            def trigger_cuga_taskrun():
                taskrun_manifest = os.path.join(self.workspace_dir, "tenant0-upgrade-task", "20-taskrun.yaml")
                stdout, _, _ = self.run_cmd(
                    f"kubectl create -f {taskrun_manifest} -o jsonpath='{{.metadata.name}}'"
                )
                self.taskrun_name = stdout.strip()
                if not self.taskrun_name:
                    raise AssertionError("Failed to capture created TaskRun name")
                return f"Created TaskRun: {self.taskrun_name}"

            self.record_step(
                "Trigger TaskRun",
                "Launch Tekton ArgoCD upgrade runner for CUGA package",
                trigger_cuga_taskrun
            )

            self.record_step(
                "Wait for TaskRun Completion",
                "Monitor TaskRun execution until terminal status Succeeded",
                lambda: self.wait_for_taskrun(timeout_s=300)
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
                "Assert outcome is successful for CUGA precheck",
                verify_results
            )

            def verify_status_cm():
                stdout, _, rc = self.run_cmd(
                    "kubectl get cm tenant0-upgrade-status-cuga -n agent-service-broker -o yaml",
                    check=False
                )
                if rc != 0:
                    raise AssertionError(f"Failed to find tenant0-upgrade-status-cuga in agent-service-broker: {stdout}")
                return f"tenant0-upgrade-status-cuga:\n{stdout}"

            self.record_step(
                "Verify Status ConfigMap",
                "Confirm tenant0-upgrade-status-cuga was populated in agent-service-broker",
                verify_status_cm
            )

        finally:
            self.generate_html_report()

        return 0 if self.passed else 1

if __name__ == "__main__":
    runner = CugaPrecheckTest()
    sys.exit(runner.run())
