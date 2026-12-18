#!/usr/bin/env python3
"""
Unit and Integration Test Suite for ArgoCD Package Runner (SOVCORE-256)
Tests all edge cases, race conditions, stale operation filtering, hook phases,
error handling, and Tekton result generation using a mock Kubernetes/ArgoCD API server.
"""

import http.server
import json
import os
import shutil
import ssl
import sys
import tempfile
import threading
import time
import unittest
import urllib.request


class MockK8sHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Suppress console logging during tests

    def do_GET(self):
        routes = self.server.routes.get("GET", {})
        for pattern, response in routes.items():
            if pattern in self.path or self.path.startswith(pattern):
                data = response() if callable(response) else response
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
                return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode()) if content_length else {}
        self.server.recorded_calls.append({"method": "POST", "path": self.path, "body": body})

        routes = self.server.routes.get("POST", {})
        for pattern, response in routes.items():
            if pattern in self.path:
                status, data = response(body) if callable(response) else (201, response)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
                return
        self.send_response(201)
        self.end_headers()

    def do_PATCH(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode()) if content_length else {}
        self.server.recorded_calls.append({"method": "PATCH", "path": self.path, "body": body})

        routes = self.server.routes.get("PATCH", {})
        for pattern, response in routes.items():
            if pattern in self.path:
                status, data = response(body) if callable(response) else (200, response)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
                return
        self.send_response(200)
        self.end_headers()

    def do_PUT(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode()) if content_length else {}
        self.server.recorded_calls.append({"method": "PUT", "path": self.path, "body": body})
        self.send_response(200)
        self.end_headers()


class MockK8sServer:
    def __init__(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), MockK8sHandler)
        self.port = self.server.server_address[1]
        self.server.routes = {"GET": {}, "POST": {}, "PATCH": {}, "PUT": {}}
        self.server.recorded_calls = []
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.daemon = True
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class TestArgoCDPackageRunner(unittest.TestCase):
    def setUp(self):
        self.mock_k8s = MockK8sServer()
        self.tmp_dir = tempfile.mkdtemp()
        self.sa_dir = os.path.join(self.tmp_dir, "sa")
        os.makedirs(self.sa_dir, exist_ok=True)
        with open(os.path.join(self.sa_dir, "token"), "w") as f:
            f.write("mock-token")
        with open(os.path.join(self.sa_dir, "namespace"), "w") as f:
            f.write("tenant0-upgrade")
        with open(os.path.join(self.sa_dir, "ca.crt"), "w") as f:
            f.write("mock-ca")

        self.result_dir = os.path.join(self.tmp_dir, "results")
        os.makedirs(self.result_dir, exist_ok=True)
        self.result_files = {
            "outcome": os.path.join(self.result_dir, "outcome"),
            "applied-revision": os.path.join(self.result_dir, "applied-revision"),
            "app-refs": os.path.join(self.result_dir, "app-refs"),
            "package-report": os.path.join(self.result_dir, "package-report"),
            "diagnostic-details": os.path.join(self.result_dir, "diagnostic-details"),
            "discovered-apps": os.path.join(self.result_dir, "discovered-apps"),
            "app-count": os.path.join(self.result_dir, "app-count"),
        }

    def tearDown(self):
        self.mock_k8s.stop()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def run_runner_script(self, env_overrides=None):
        """Extracts and executes the python script from task-tenant0-upgrade-argocd-runner-v1.yaml against the mock server."""
        task_path = os.path.join(os.path.dirname(__file__), "task-tenant0-upgrade-argocd-runner-v1.yaml")
        if not os.path.exists(task_path):
            task_path = os.path.join(os.path.dirname(__file__), "10-task.yaml")
        with open(task_path) as f:
            content = f.read()

        script_idx = content.find("script: |")
        script_content = content[script_idx + len("script: |"):]
        lines = [line[8:] for line in script_content.splitlines() if line.startswith("        ") or line == ""]
        script_code = "\n".join(lines)

        # Replace kubernetes API host with mock server
        mock_host = f"http://127.0.0.1:{self.mock_k8s.port}"
        script_code = script_code.replace("https://kubernetes.default.svc", mock_host)
        script_code = script_code.replace("/var/run/secrets/kubernetes.io/serviceaccount", self.sa_dir)
        script_code = script_code.replace("ssl.create_default_context(cafile=f\"{sa_path}/ca.crt\")", "None")

        for k, v in self.result_files.items():
            script_code = script_code.replace(f"$(results.{k}.path)", v)

        script_file = os.path.join(self.tmp_dir, "runner.py")
        with open(script_file, "w") as f:
            f.write(script_code)

        env = os.environ.copy()
        env.update({
            "HUB_NAMESPACE": "openshift-gitops",
            "LABEL_SELECTOR": "sovereigncore.ibm.com/upgrade-package=true",
            "TARGET_REVISION": "v1.2.0",
            "HELM_PARAMS": "{}",
            "TIMEOUT_SECONDS": "5",
            "POLL_SECONDS": "1",
            "RUN_ID": "test-run-1",
        })
        if env_overrides:
            env.update(env_overrides)

        import subprocess
        proc = subprocess.run([sys.executable, script_file], env=env, capture_output=True, text=True)
        return proc

    def read_result(self, name):
        p = self.result_files.get(name)
        if p and os.path.exists(p):
            with open(p) as f:
                return f.read().strip()
        return None

    def test_01_successful_upgrade_e2e(self):
        """Scenario: App unfreezes, runs PreSync -> Sync -> PostSync and converges to Synced & Healthy."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync", "revision": "old-sha"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            elif call_count["poll"] == 2:
                # Polling state 1: Running PreSync hook
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "OutOfSync", "revision": "new-sha"},
                        "health": {"status": "Progressing"},
                        "operationState": {
                            "phase": "Running",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {
                                "resources": [
                                    {"name": "claas-presync", "kind": "Job", "hookType": "PreSync", "hookPhase": "Running"}
                                ]
                            }
                        }
                    }
                }
            else:
                # Polling state 2: Succeeded, Synced & Healthy
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "Synced", "revision": "new-sha"},
                        "health": {"status": "Healthy"},
                        "operationState": {
                            "phase": "Succeeded",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {
                                "revision": "new-sha",
                                "resources": [
                                    {"name": "claas-presync", "kind": "Job", "hookType": "PreSync", "hookPhase": "Succeeded"},
                                    {"name": "claas-deploy", "kind": "Deployment", "status": "Synced"},
                                    {"name": "claas-postsync", "kind": "Job", "hookType": "PostSync", "hookPhase": "Succeeded"}
                                ]
                            }
                        }
                    }
                }

        self.latest_initiated_by = ""

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch

        # ConfigMap handler (POST returns 201, PATCH returns 200)
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0, f"Script failed with stderr: {proc.stderr}")
        self.assertEqual(self.read_result("outcome"), "upgraded")
        self.assertEqual(self.read_result("applied-revision"), "v1.2.0")

        # Verify package report is valid JSON array of objects
        raw_report = json.loads(self.read_result("package-report"))
        self.assertIsInstance(raw_report, list)
        self.assertEqual(len(raw_report), 1)
        item = raw_report[0]
        self.assertEqual(item["service"], "claas")
        self.assertEqual(item["outcome"], "upgraded")
        self.assertEqual(item["sync"], "Synced")
        self.assertEqual(item["health"], "Healthy")

    def test_02_idempotency_nothing_to_do(self):
        """Scenario: App is already at target revision, Synced & Healthy. No sync should be triggered."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {}  # Not frozen
            },
            "spec": {"source": {"targetRevision": "v1.2.0"}},
            "status": {
                "sync": {"status": "Synced", "revision": "commit-123"},
                "health": {"status": "Healthy"},
                "operationState": {"phase": "Succeeded"}
            }
        }

        self.mock_k8s.server.routes["GET"]["/applications"] = {"items": [app_state]}
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.read_result("outcome"), "nothing-to-do")

        # Verify no PATCH was sent to applications
        app_patches = [c for c in self.mock_k8s.server.recorded_calls if c["method"] == "PATCH" and "applications" in c["path"]]
        self.assertEqual(len(app_patches), 0, "No sync PATCH should be sent when already up to date")

    def test_03_stale_operation_filtering(self):
        """Scenario: Initial status holds an old Failed operation from hours ago. Runner must ignore it until new op starts."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync", "revision": "old-sha"},
                "health": {"status": "Degraded"},
                "operationState": {
                    "phase": "Failed",
                    "startedAt": "2026-01-01T00:00:00Z",  # Stale
                    "operation": {"initiatedBy": {"username": "old-pipeline"}}
                }
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            elif call_count["poll"] == 2:
                # Still showing stale operation for 1 iteration
                return app_state
            else:
                # Now showing fresh Succeeded operation
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "Synced", "revision": "new-sha"},
                        "health": {"status": "Healthy"},
                        "operationState": {
                            "phase": "Succeeded",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {"revision": "new-sha", "resources": []}
                        }
                    }
                }

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.read_result("outcome"), "upgraded")

    def test_04_presync_hook_failure(self):
        """Scenario: PreSync hook Job fails -> Runner halts with outcome 'failed' and reports error details."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            else:
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "OutOfSync"},
                        "health": {"status": "Degraded"},
                        "operationState": {
                            "phase": "Failed",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "message": "one or more synchronization tasks are not completed",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {
                                "resources": [
                                    {
                                        "name": "claas-db-migration",
                                        "kind": "Job",
                                        "hookType": "PreSync",
                                        "hookPhase": "Failed",
                                        "message": "Job has reached the specified backoff limit (exit code 1)"
                                    }
                                ]
                            }
                        }
                    }
                }

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 1, "Failed sync should exit with code 1")
        self.assertEqual(self.read_result("outcome"), "failed")
        diag = self.read_result("diagnostic-details")
        self.assertIn("claas", diag)
        self.assertIn("backoff limit", diag)

    def test_05_duplicate_execution_rejection(self):
        """Scenario: App already has an in-flight operation -> Runner must reject duplicate execution."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "operation": {"sync": {}},
            "status": {
                "operationState": {"phase": "Running"}
            }
        }

        self.mock_k8s.server.routes["GET"]["/applications"] = {"items": [app_state]}

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        self.assertIn("ongoing operation in progress", self.read_result("diagnostic-details"))

    def test_06_configmap_merge_patch_on_conflict(self):
        """Scenario: When ConfigMap already exists (409 Conflict), runner patches it seamlessly."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"}
            },
            "spec": {"source": {"targetRevision": "v1.2.0"}},
            "status": {
                "sync": {"status": "Synced", "revision": "commit-123"},
                "health": {"status": "Healthy"},
                "operationState": {"phase": "Succeeded"}
            }
        }

        self.mock_k8s.server.routes["GET"]["/applications"] = {"items": [app_state]}
        # POST returns 409 Conflict
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (409, {"message": "AlreadyExists"})
        # PATCH returns 200 OK
        patched_cm = {}
        def handle_cm_patch(body):
            patched_cm.update(body)
            return 200, body
        self.mock_k8s.server.routes["PATCH"]["/configmaps/tenant0-upgrade-events-claas"] = handle_cm_patch

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(patched_cm.get("metadata", {}).get("name"), "tenant0-upgrade-events-claas")

    def test_07_postsync_failure_with_error_extraction(self):
        """Scenario: PreSync and Sync succeed, PostSync smoke test fails -> Detailed error extracted."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            else:
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "Synced"},
                        "health": {"status": "Degraded"},
                        "operationState": {
                            "phase": "Failed",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "message": "one or more synchronization tasks are not completed",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {
                                "resources": [
                                    {"name": "claas-presync", "kind": "Job", "hookType": "PreSync", "hookPhase": "Succeeded"},
                                    {"name": "claas-deploy", "kind": "Deployment", "status": "Synced"},
                                    {
                                        "name": "claas-smoke-test",
                                        "kind": "Job",
                                        "hookType": "PostSync",
                                        "hookPhase": "Failed",
                                        "message": "Smoke test endpoint /healthz returned HTTP 503"
                                    }
                                ]
                            }
                        }
                    }
                }

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        diag = self.read_result("diagnostic-details")
        self.assertIn("Smoke test endpoint /healthz returned HTTP 503", diag)

    def test_08_timeout_and_operation_cancellation(self):
        """Scenario: Sync stays in Running state past timeout -> Runner cancels operation and fails."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""
        canceled_operations = []

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            else:
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "OutOfSync"},
                        "health": {"status": "Progressing"},
                        "operationState": {
                            "phase": "Running",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {"resources": []}
                        }
                    }
                }

        def handle_patch(body):
            if "operation" in body:
                if body["operation"] is None:
                    canceled_operations.append(body)
                else:
                    self.latest_initiated_by = body["operation"].get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script(env_overrides={"TIMEOUT_SECONDS": "2", "POLL_SECONDS": "1"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        self.assertIn("Timeout", self.read_result("diagnostic-details"))
        self.assertGreaterEqual(len(canceled_operations), 1, "Operation cancellation PATCH must be sent")

    def test_09_invalid_input_validation(self):
        """Scenario: Malicious or invalid hub-namespace or target-revision rejected immediately."""
        proc = self.run_runner_script(env_overrides={"HUB_NAMESPACE": "INVALID/NAMESPACE!!"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        self.assertIn("Invalid hub-namespace", self.read_result("diagnostic-details"))

        proc2 = self.run_runner_script(env_overrides={"TARGET_REVISION": "invalid rev with spaces & semicolons;"})
        self.assertEqual(proc2.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        self.assertIn("Invalid target-revision", self.read_result("diagnostic-details"))

    def test_10_multi_app_mixed_state(self):
        """Scenario: 2 apps discovered: App 1 is already OK (nothing-to-do), App 2 needs upgrade and succeeds."""
        app1 = {
            "metadata": {
                "name": "aiiaas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "aiiaas"},
                "annotations": {}
            },
            "spec": {"source": {"targetRevision": "v1.2.0"}},
            "status": {
                "sync": {"status": "Synced", "revision": "sha-aiiaas"},
                "health": {"status": "Healthy"},
                "operationState": {"phase": "Succeeded"}
            }
        }
        app2 = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "v1.1.0"}},
            "status": {
                "sync": {"status": "OutOfSync"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""

        def get_apps():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app1, app2]}
            else:
                return {
                    **app2,
                    "status": {
                        "sync": {"status": "Synced", "revision": "sha-claas-new"},
                        "health": {"status": "Healthy"},
                        "operationState": {
                            "phase": "Succeeded",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {"revision": "sha-claas-new", "resources": []}
                        }
                    }
                }

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app2

        self.mock_k8s.server.routes["GET"]["/applications"] = get_apps
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.read_result("outcome"), "upgraded")

        raw_report = json.loads(self.read_result("package-report"))
        self.assertEqual(len(raw_report), 2)
        parsed = {x["service"]: x for x in raw_report}
        self.assertEqual(parsed["aiiaas"]["outcome"], "nothing-to-do")
        self.assertEqual(parsed["claas"]["outcome"], "upgraded")

    def test_11_no_matching_applications(self):
        """Scenario: Label selector returns 0 applications -> Fails gracefully with submission failure."""
        self.mock_k8s.server.routes["GET"]["/applications"] = {"items": []}
        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read_result("outcome"), "failed")
        self.assertIn("No ArgoCD Applications matched", self.read_result("diagnostic-details"))

    def test_12_empty_target_revision_syncs_current(self):
        """Scenario: target-revision is empty string -> Runner preserves current revision and triggers sync."""
        app_state = {
            "metadata": {
                "name": "claas-upgrade-pkg",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "claas"},
                "annotations": {"argocd.argoproj.io/skip-reconcile": "true"}
            },
            "spec": {"source": {"targetRevision": "main"}},
            "status": {
                "sync": {"status": "OutOfSync"},
                "health": {"status": "Progressing"},
                "operationState": {"phase": "Succeeded", "startedAt": "2026-01-01T00:00:00Z"}
            }
        }

        call_count = {"poll": 0}
        self.latest_initiated_by = ""

        def get_app():
            call_count["poll"] += 1
            if call_count["poll"] == 1:
                return {"items": [app_state]}
            else:
                return {
                    **app_state,
                    "status": {
                        "sync": {"status": "Synced", "revision": "sha-main-123"},
                        "health": {"status": "Healthy"},
                        "operationState": {
                            "phase": "Succeeded",
                            "startedAt": "2026-12-10T14:00:00Z",
                            "operation": {"initiatedBy": {"username": self.latest_initiated_by}},
                            "syncResult": {"revision": "sha-main-123", "resources": []}
                        }
                    }
                }

        def handle_patch(body):
            op = body.get("operation", {})
            self.latest_initiated_by = op.get("initiatedBy", {}).get("username", "")
            return 200, app_state

        self.mock_k8s.server.routes["GET"]["/applications"] = get_app
        self.mock_k8s.server.routes["PATCH"]["/applications/claas-upgrade-pkg"] = handle_patch
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)
        self.mock_k8s.server.routes["PATCH"]["/configmaps"] = lambda b: (200, b)

        proc = self.run_runner_script(env_overrides={"TARGET_REVISION": ""})
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.read_result("outcome"), "upgraded")

    def test_13_contract_configmap_package_discovery(self):
        """Scenario: Discover package via registration ConfigMap (package.yaml schemaVersion: v1) per SOVCORE-256."""
        pkg_cm = {
            "metadata": {
                "name": "tenant0-upgrade-package-agentsaas",
                "namespace": "openshift-gitops",
                "labels": {
                    "tenant0.sovereigncore.ibm.com/upgrade-package": "true",
                    "sovereigncore.ibm.com/upgrade-package": "true"
                }
            },
            "data": {
                "package.yaml": (
                    "schemaVersion: v1\n"
                    "service:\n"
                    "  name: agentsaas\n"
                    "  bucket: remaining\n"
                    "type: argocd\n"
                    "statusConfigMap:\n"
                    "  name: tenant0-upgrade-status-agentsaas\n"
                    "  namespace: agentsaas-system\n"
                    "argocd:\n"
                    "  appOfApps: agentsaas-upgrade-parent\n"
                )
            }
        }
        parent_app = {
            "metadata": {
                "name": "agentsaas-upgrade-parent",
                "namespace": "openshift-gitops",
                "labels": {"sovereigncore.ibm.com/service": "agentsaas"}
            },
            "spec": {"source": {"targetRevision": "v1.2.0"}},
            "status": {
                "sync": {"status": "Synced", "revision": "commit-agentsaas-123"},
                "health": {"status": "Healthy"},
                "operationState": {"phase": "Succeeded"}
            }
        }

        self.mock_k8s.server.routes["GET"]["/configmaps"] = {"items": [pkg_cm]}
        self.mock_k8s.server.routes["GET"]["/applications/agentsaas-upgrade-parent"] = parent_app
        self.mock_k8s.server.routes["GET"]["/applications"] = {"items": []}
        self.mock_k8s.server.routes["POST"]["/configmaps"] = lambda b: (201, b)

        proc = self.run_runner_script()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.read_result("outcome"), "nothing-to-do")
        self.assertIn("agentsaas-upgrade-parent", self.read_result("discovered-apps"))


if __name__ == "__main__":
    unittest.main()
