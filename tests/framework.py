#!/usr/bin/env python3
"""
Shared Base Test Framework for Sovereign Core Tenant0 Upgrade Test Suite
Feature: SOVCORE-256 / SC-1485 (ArgoCD Runner)

Provides:
- Command execution with robust error handling
- Idempotent cluster preconditions setup (Ensure State)
- TaskRun triggering and monitoring
- Capturing mandatory cluster outputs (spoke CM, hub CM, task results)
- Standalone HTML report generation (<test_name>_<YYYYMMDD_HHMMSS>.html)
"""

import sys
import os
import time
import json
import subprocess
from datetime import datetime

class BaseUpgradeTest:
    def __init__(self, test_name, description=""):
        self.test_name = test_name
        self.description = description
        self.start_time = datetime.now()
        self.steps = []
        self.cluster_outputs = {}
        self.passed = True
        self.taskrun_name = None

        self.workspace_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.reports_dir = os.path.join(self.workspace_dir, "reports")
        os.makedirs(self.reports_dir, exist_ok=True)

    def run_cmd(self, cmd, check=True):
        """Execute shell command and return stdout, stderr, returncode."""
        res = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if check and res.returncode != 0:
            raise RuntimeError(f"Command failed (exit {res.returncode}): {cmd}\nStderr: {res.stderr.strip()}")
        return res.stdout.strip(), res.stderr.strip(), res.returncode

    def record_step(self, name, description, func):
        """Execute a test step and record status/duration/details."""
        step_start = time.time()
        print(f"\n[RUNNING] Step {len(self.steps) + 1}: {name} - {description}")
        status = "PASSED"
        details = ""
        try:
            details = func()
            print(f"  └── \033[92m[PASSED]\033[0m {details or 'OK'}")
        except Exception as e:
            status = "FAILED"
            self.passed = False
            details = str(e)
            print(f"  └── \033[91m[FAILED]\033[0m {details}")

        step_duration = round(time.time() - step_start, 2)
        self.steps.append({
            "number": len(self.steps) + 1,
            "name": name,
            "description": description,
            "status": status,
            "duration": f"{step_duration}s",
            "details": details
        })

    def ensure_postgres_deployed(self):
        """
        Ensure State: Verify that PostgreSQL package registration and parent app exist.
        If not, or if degraded, automatically applies manifests.
        """
        reg_cm = os.path.join(self.workspace_dir, "fixtures", "argocd-package-postgres", "00-package-registration-cm.yaml")
        parent_app = os.path.join(self.workspace_dir, "fixtures", "argocd-package-postgres", "10-parent-app.yaml")
        rbac_file = os.path.join(self.workspace_dir, "tenant0-upgrade-task", "00-rbac.yaml")
        task_file = os.path.join(self.workspace_dir, "tenant0-upgrade-task", "task-tenant0-upgrade-argocd-runner-v1.yaml")

        self.run_cmd(f"kubectl apply -f {rbac_file}")
        self.run_cmd(f"kubectl apply -f {task_file}")
        self.run_cmd(f"kubectl apply -f {reg_cm}")

        # Apply parent app with skip-reconcile: "true"
        self.run_cmd(f"kubectl apply -f {parent_app}")

        # Ensure no other conflicting test packages are running
        self.run_cmd("kubectl delete cm tenant0-upgrade-package-vmaas -n openshift-gitops --ignore-not-found=true")
        self.run_cmd("kubectl delete application.argoproj.io vmaas-upgrade-parent -n openshift-gitops --ignore-not-found=true")
        # Ensure no lingering TaskRuns from prior aborted runs
        self.run_cmd("kubectl delete taskrun -n openshift-pipelines -l tekton.dev/task=tenant0-upgrade-argocd-runner-v1 --grace-period=0 --force --ignore-not-found=true", check=False)

        return "PostgreSQL package registration, parent App-of-Apps, and runner RBAC ensured on cluster."

    def patch_parent_app_params(self, params_dict):
        """Patch Helm parameters in postgres-upgrade-parent to simulate test conditions."""
        params_list = [{"name": k, "value": str(v)} for k, v in params_dict.items()]
        patch_json = {
            "spec": {
                "source": {
                    "helm": {
                        "parameters": params_list
                    }
                }
            }
        }
        self.run_cmd(f"kubectl patch application.argoproj.io postgres-upgrade-parent -n openshift-gitops --type=merge -p '{json.dumps(patch_json)}'")
        self.run_cmd("kubectl patch application.argoproj.io postgres-upgrade-parent -n openshift-gitops --type=merge -p '{\"operation\":null}'", check=False)
        self.run_cmd("kubectl patch application.argoproj.io postgres-upgrade-precheck postgres-upgrade-upgrade postgres-upgrade-health -n openshift-gitops --type=merge -p '{\"operation\":null}'", check=False)
        return f"Patched postgres-upgrade-parent Helm parameters: {params_dict}"

    def reset_parent_app_params(self):
        """Reset Helm parameters to clean defaults and clear any stuck operations."""
        parent_app = os.path.join(self.workspace_dir, "fixtures", "argocd-package-postgres", "10-parent-app.yaml")
        # Cleanly delete any stale parent and child apps
        self.run_cmd("kubectl delete application.argoproj.io postgres-upgrade-parent postgres-upgrade-precheck postgres-upgrade-upgrade postgres-upgrade-health -n openshift-gitops --ignore-not-found=true", check=False)
        # Re-apply fresh parent app
        self.run_cmd(f"kubectl apply -f {parent_app}")

        # Self-heal database pod if it was left in ErrImagePull from upgrade failure tests
        stdout, _, _ = self.run_cmd("kubectl get pods -n tenant0-postgres -l sovereigncore.ibm.com/service=postgres -o jsonpath='{.items[0].status.containerStatuses[0].state.waiting.reason}'", check=False)
        if stdout in ("ErrImagePull", "ImagePullBackOff", "CrashLoopBackOff"):
            self.run_cmd("kubectl delete pod -n tenant0-postgres -l sovereigncore.ibm.com/service=postgres --grace-period=0 --force", check=False)

        return "Reset postgres-upgrade-parent Helm parameters to defaults and cleared lingering operations."

    def trigger_upgrade_taskrun(self):
        """Trigger a fresh TaskRun and record its name."""
        taskrun_manifest = os.path.join(self.workspace_dir, "tenant0-upgrade-task", "20-taskrun.yaml")
        stdout, _, _ = self.run_cmd(f"kubectl create -f {taskrun_manifest} -o jsonpath='{{.metadata.name}}'")
        self.taskrun_name = stdout.strip()
        if not self.taskrun_name:
            raise AssertionError("Failed to capture created TaskRun name")
        return f"Created TaskRun: {self.taskrun_name}"

    def wait_for_taskrun(self, timeout_s=480):
        """Wait for TaskRun to reach terminal state."""
        if not self.taskrun_name:
            raise RuntimeError("No active TaskRun name recorded")

        deadline = time.time() + timeout_s
        terminal_status = None
        while time.time() < deadline:
            stdout, _, rc = self.run_cmd(
                f"kubectl get taskrun {self.taskrun_name} -n openshift-pipelines -o jsonpath='{{.status.conditions[0].status}}:{{.status.conditions[0].reason}}'",
                check=False
            )
            if rc == 0 and ":" in stdout:
                cond_status, reason = stdout.split(":", 1)
                if cond_status in ("True", "False"):
                    terminal_status = (cond_status, reason)
                    break
            time.sleep(3)

        if not terminal_status:
            raise TimeoutError(f"TaskRun {self.taskrun_name} did not complete within {timeout_s}s")

        cond_status, reason = terminal_status
        return cond_status, reason

    def get_tekton_results(self):
        """Fetch Tekton results as a dictionary."""
        stdout, _, _ = self.run_cmd(f"kubectl get taskrun {self.taskrun_name} -n openshift-pipelines -o jsonpath='{{.status.results}}'", check=False)
        if not stdout or not stdout.strip():
            return {}
        try:
            results = json.loads(stdout)
            return {r["name"]: r["value"] for r in results}
        except Exception:
            return {}

    def capture_cluster_outputs(self):
        """Collect the 3 mandatory cluster artifacts."""
        # 1. Spoke Status ConfigMap
        cmd1 = "kubectl get cm tenant0-upgrade-status-postgres -n tenant0-postgres -o yaml"
        out1, err1, _ = self.run_cmd(cmd1, check=False)
        self.cluster_outputs["1. Spoke Status ConfigMap (tenant0-postgres/tenant0-upgrade-status-postgres)"] = {
            "cmd": cmd1,
            "output": out1 or err1
        }

        # 2. Hub Events ConfigMap
        cmd2 = "kubectl get cm tenant0-upgrade-events-postgres -n openshift-pipelines -o yaml"
        out2, err2, _ = self.run_cmd(cmd2, check=False)
        self.cluster_outputs["2. Hub Events ConfigMap (openshift-pipelines/tenant0-upgrade-events-postgres)"] = {
            "cmd": cmd2,
            "output": out2 or err2
        }

        # 3. Latest TaskRun Results
        cmd3 = "kubectl get taskrun -n openshift-pipelines -l tekton.dev/task=tenant0-upgrade-argocd-runner-v1 --sort-by=.metadata.creationTimestamp -o jsonpath='{.items[-1].status.results}' | jq ."
        out3, err3, _ = self.run_cmd(cmd3, check=False)
        self.cluster_outputs["3. Latest TaskRun Results (openshift-pipelines)"] = {
            "cmd": cmd3,
            "output": out3 or err3
        }

        return "Successfully captured all 3 cluster status artifacts."

    def generate_html_report(self):
        """Generate standalone HTML report with CSS and artifacts."""
        end_time = datetime.now()
        duration_s = round((end_time - self.start_time).total_seconds(), 2)
        timestamp_str = self.start_time.strftime("%Y%m%d_%H%M%S")
        report_filename = f"{self.test_name}_{timestamp_str}.html"
        report_path = os.path.join(self.reports_dir, report_filename)

        status_class = "badge-pass" if self.passed else "badge-fail"
        status_text = "PASSED" if self.passed else "FAILED"

        rows_html = ""
        for s in self.steps:
            st_class = "badge-pass" if s["status"] == "PASSED" else "badge-fail"
            rows_html += f"""
            <tr>
                <td style="text-align: center; font-weight: bold;">{s['number']}</td>
                <td style="font-weight: 600;">{s['name']}</td>
                <td>{s['description']}</td>
                <td style="text-align: center;"><span class="badge {st_class}">{s['status']}</span></td>
                <td style="text-align: center; color: #57606a;">{s['duration']}</td>
                <td style="font-family: monospace; font-size: 13px;">{s['details']}</td>
            </tr>
            """

        artifacts_html = ""
        for title, item in self.cluster_outputs.items():
            artifacts_html += f"""
            <div class="artifact-card">
                <div class="artifact-header">
                    <strong>{title}</strong>
                    <span class="cmd-badge"><code>{item['cmd']}</code></span>
                </div>
                <pre class="code-block"><code>{item['output']}</code></pre>
            </div>
            """

        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Test Report: {self.test_name}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background-color: #f6f8fa;
            color: #1f2328;
            margin: 0;
            padding: 24px;
            line-height: 1.5;
        }}
        .container {{
            max-width: 1100px;
            margin: 0 auto;
            background: #ffffff;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(31,35,40,0.12);
            border: 1px solid #d0d7de;
            overflow: hidden;
        }}
        .header {{
            padding: 24px 32px;
            border-bottom: 1px solid #d0d7de;
            background: #fdfefe;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .header-title h1 {{
            margin: 0 0 6px 0;
            font-size: 22px;
            color: #1f2328;
        }}
        .header-title p {{
            margin: 0;
            font-size: 13px;
            color: #57606a;
        }}
        .badge {{
            display: inline-block;
            padding: 4px 12px;
            font-size: 13px;
            font-weight: 600;
            border-radius: 20px;
            text-transform: uppercase;
        }}
        .badge-pass {{
            background-color: #dafbe1;
            color: #1a7f37;
            border: 1px solid #aceebb;
        }}
        .badge-fail {{
            background-color: #ffebe9;
            color: #cf222e;
            border: 1px solid #ffc1c0;
        }}
        .section {{
            padding: 24px 32px;
        }}
        .section h2 {{
            font-size: 16px;
            margin: 0 0 16px 0;
            border-bottom: 2px solid #e1e4e8;
            padding-bottom: 8px;
            color: #24292f;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 14px;
            margin-bottom: 24px;
        }}
        th, td {{
            padding: 10px 14px;
            border: 1px solid #d0d7de;
            vertical-align: middle;
        }}
        th {{
            background-color: #f6f8fa;
            font-weight: 600;
            text-align: left;
            color: #24292f;
        }}
        .artifact-card {{
            margin-bottom: 20px;
            border: 1px solid #d0d7de;
            border-radius: 6px;
            overflow: hidden;
        }}
        .artifact-header {{
            background: #f6f8fa;
            padding: 10px 16px;
            font-size: 13px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #d0d7de;
        }}
        .cmd-badge code {{
            background: #e1e4e8;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 12px;
            color: #24292f;
        }}
        .code-block {{
            margin: 0;
            padding: 14px 16px;
            background: #0d1117;
            color: #e6edf3;
            font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
            font-size: 12px;
            overflow-x: auto;
            max-height: 400px;
        }}
        .footer {{
            padding: 16px 32px;
            border-top: 1px solid #d0d7de;
            background: #f6f8fa;
            text-align: center;
            font-size: 12px;
            color: #57606a;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div class="header-title">
                <h1>Tenant0 Upgrade Test: {self.test_name}</h1>
                <p>{self.description} &bull; Date: {self.start_time.strftime("%Y-%m-%d %H:%M:%S")} &bull; Duration: {duration_s}s</p>
            </div>
            <div>
                <span class="badge {status_class}" style="font-size: 15px; padding: 6px 16px;">{status_text}</span>
            </div>
        </div>

        <div class="section">
            <h2>Test Execution Steps</h2>
            <table>
                <thead>
                    <tr>
                        <th style="width: 40px; text-align: center;">#</th>
                        <th style="width: 180px;">Step Name</th>
                        <th>Description</th>
                        <th style="width: 100px; text-align: center;">Status</th>
                        <th style="width: 80px; text-align: center;">Duration</th>
                        <th>Execution Details</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>

            <h2>Cluster Status Artifacts (End of Test)</h2>
            {artifacts_html}
        </div>

        <div class="footer">
            Generated automatically by Sovereign Core Tenant0 Upgrade Test Suite &bull; Test: {self.test_name}
        </div>
    </div>
</body>
</html>
"""
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(html_content)

        print(f"\n================================================================================")
        print(f"Test Execution: {'\033[92mPASSED\033[0m' if self.passed else '\033[91mFAILED\033[0m'}")
        print(f"HTML Report generated at: \033[94m{report_path}\033[0m")
        print(f"================================================================================\n")

        print("=== 1. Spoke Status ConfigMap (tenant0-postgres/tenant0-upgrade-status-postgres) ===")
        print(self.cluster_outputs.get("1. Spoke Status ConfigMap (tenant0-postgres/tenant0-upgrade-status-postgres)", {}).get("output", ""))
        print("\n=== 2. Hub Events ConfigMap (openshift-pipelines/tenant0-upgrade-events-postgres) ===")
        print(self.cluster_outputs.get("2. Hub Events ConfigMap (openshift-pipelines/tenant0-upgrade-events-postgres)", {}).get("output", ""))
        print("\n=== 3. Latest TaskRun Results (openshift-pipelines) ===")
        print(self.cluster_outputs.get("3. Latest TaskRun Results (openshift-pipelines)", {}).get("output", ""))

        return report_path
