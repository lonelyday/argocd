#!/usr/bin/env python3
"""
Master Test Suite Runner for Sovereign Core Tenant0 Upgrade (SOVCORE-256 / SC-1485)
Runs all automated scenario tests and generates a consolidated HTML Dashboard report.
"""

import sys
import os
import time
import subprocess
from datetime import datetime

TEST_SCRIPTS = [
    ("test_01_nothing_to_do.py", "Scenario 1: Idempotency (Nothing-to-do)"),
    ("test_02_dormant_service.py", "Scenario 2: Dormant / Inactive Service (0 instances)"),
    ("test_03_precheck_failure.py", "Scenario 3: Wave 0 PreCheck Rejection"),
    ("test_04_upgrade_failure.py", "Scenario 4: Wave 1 Upgrade Deployment Failure"),
    ("test_05_health_failure.py", "Scenario 5: Wave 2 Health & Data Integrity Failure"),
    ("test_06_rerun_convergence.py", "Scenario 6: Remediation & Re-run Convergence"),
    ("test_07_happy_path.py", "Scenario 7: Full Happy Path Upgrade"),
]

def main():
    start_time = datetime.now()
    tests_dir = os.path.dirname(os.path.abspath(__file__))
    workspace_dir = os.path.abspath(os.path.join(tests_dir, ".."))
    reports_dir = os.path.join(workspace_dir, "reports")
    os.makedirs(reports_dir, exist_ok=True)

    print("================================================================================")
    print("Sovereign Core Tenant0 Upgrade - Master Test Suite Runner")
    print(f"Start Time: {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total Scenarios to Execute: {len(TEST_SCRIPTS)}")
    print("================================================================================\n")

    results = []
    overall_passed = True

    for filename, desc in TEST_SCRIPTS:
        script_path = os.path.join(tests_dir, filename)
        if not os.path.exists(script_path):
            print(f"Warning: Script not found: {script_path}")
            continue

        print(f"\n>>> Executing: {filename} ({desc})")
        t0 = time.time()
        res = subprocess.run([sys.executable, script_path], cwd=tests_dir)
        duration_s = round(time.time() - t0, 2)
        passed = (res.returncode == 0)
        if not passed:
            overall_passed = False

        status_str = "\033[92mPASSED\033[0m" if passed else "\033[91mFAILED\033[0m"
        print(f">>> Result: {status_str} (Duration: {duration_s}s)")

        results.append({
            "file": filename,
            "description": desc,
            "passed": passed,
            "duration": f"{duration_s}s",
            "exit_code": res.returncode
        })

    end_time = datetime.now()
    total_duration = round((end_time - start_time).total_seconds(), 2)

    # Generate Summary HTML Dashboard
    timestamp_str = start_time.strftime("%Y%m%d_%H%M%S")
    dashboard_path = os.path.join(reports_dir, f"test_dashboard_summary_{timestamp_str}.html")

    rows_html = ""
    for idx, r in enumerate(results, 1):
        st_class = "badge-pass" if r["passed"] else "badge-fail"
        st_text = "PASSED" if r["passed"] else "FAILED"
        rows_html += f"""
        <tr>
            <td style="text-align: center; font-weight: bold;">{idx}</td>
            <td style="font-family: monospace; font-weight: 600;">{r['file']}</td>
            <td>{r['description']}</td>
            <td style="text-align: center;"><span class="badge {st_class}">{st_text}</span></td>
            <td style="text-align: center; color: #57606a;">{r['duration']}</td>
        </tr>
        """

    passed_count = sum(1 for r in results if r["passed"])
    failed_count = len(results) - passed_count
    overall_status_class = "badge-pass" if overall_passed else "badge-fail"
    overall_status_text = "ALL PASSED" if overall_passed else f"{failed_count} FAILED"

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Tenant0 Upgrade Test Suite Dashboard</title>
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
            max-width: 1000px;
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
        .header h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
        .header p {{ margin: 0; font-size: 13px; color: #57606a; }}
        .badge {{
            display: inline-block;
            padding: 4px 12px;
            font-size: 13px;
            font-weight: 600;
            border-radius: 20px;
            text-transform: uppercase;
        }}
        .badge-pass {{ background-color: #dafbe1; color: #1a7f37; border: 1px solid #aceebb; }}
        .badge-fail {{ background-color: #ffebe9; color: #cf222e; border: 1px solid #ffc1c0; }}
        .stats {{
            display: flex;
            gap: 16px;
            padding: 16px 32px;
            background: #f6f8fa;
            border-bottom: 1px solid #d0d7de;
        }}
        .stat-card {{
            flex: 1;
            background: #ffffff;
            padding: 12px 16px;
            border-radius: 6px;
            border: 1px solid #d0d7de;
            text-align: center;
        }}
        .stat-val {{ font-size: 20px; font-weight: bold; }}
        .stat-lbl {{ font-size: 12px; color: #57606a; }}
        .section {{ padding: 24px 32px; }}
        table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
        th, td {{ padding: 10px 14px; border: 1px solid #d0d7de; }}
        th {{ background-color: #f6f8fa; font-weight: 600; text-align: left; }}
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
            <div>
                <h1>Tenant0 Upgrade Test Suite - Dashboard</h1>
                <p>Feature: SOVCORE-256 / SC-1485 &bull; Date: {start_time.strftime("%Y-%m-%d %H:%M:%S")}</p>
            </div>
            <div>
                <span class="badge {overall_status_class}" style="font-size: 15px; padding: 6px 16px;">{overall_status_text}</span>
            </div>
        </div>

        <div class="stats">
            <div class="stat-card">
                <div class="stat-val">{len(results)}</div>
                <div class="stat-lbl">Total Scenarios</div>
            </div>
            <div class="stat-card">
                <div class="stat-val" style="color: #1a7f37;">{passed_count}</div>
                <div class="stat-lbl">Passed</div>
            </div>
            <div class="stat-card">
                <div class="stat-val" style="color: #cf222e;">{failed_count}</div>
                <div class="stat-lbl">Failed</div>
            </div>
            <div class="stat-card">
                <div class="stat-val">{total_duration}s</div>
                <div class="stat-lbl">Total Duration</div>
            </div>
        </div>

        <div class="section">
            <h2>Scenario Test Results</h2>
            <table>
                <thead>
                    <tr>
                        <th style="width: 40px; text-align: center;">#</th>
                        <th style="width: 240px;">Test File</th>
                        <th>Description</th>
                        <th style="width: 100px; text-align: center;">Status</th>
                        <th style="width: 100px; text-align: center;">Duration</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
        </div>

        <div class="footer">
            Sovereign Core Platform &bull; Automated Acceptance Test Suite
        </div>
    </div>
</body>
</html>
"""
    with open(dashboard_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    print("\n================================================================================")
    print(f"Test Suite Summary: {passed_count}/{len(results)} PASSED ({total_duration}s)")
    print(f"Summary Dashboard HTML: \033[94m{dashboard_path}\033[0m")
    print("================================================================================\n")

    return 0 if overall_passed else 1

if __name__ == "__main__":
    sys.exit(main())
