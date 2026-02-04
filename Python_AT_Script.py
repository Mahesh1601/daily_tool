import requests
from requests.auth import HTTPBasicAuth
from datetime import datetime
import json
import os
import urllib3
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ================== CONFIG ==================
JENKINS_BASE_URL = "https://extendedjenkins-wavesuite.int.net.nokia.com:8443"
JENKINS_USER = "f76395a2-842f-437e-9f45-fc3a5f5a716d"
JENKINS_TOKEN = "11ae9cead860ead610179e1de174094354"

EMAIL_SENDER = "maheshkumarreddy.palepalli.ext@nokia.com"
#EMAIL_PASSWORD = "maheSh918283"
EMAIL_RECEIVERS = ["maheshkumarreddy.palepalli.ext@nokia.com"]

SMTP_SERVER = "10.130.128.30"     # change to your SMTP
SMTP_PORT = 25

#OUTPUT_FOLDER = "data"
#base_path = r"C:\Users\palepall\OneDrive - Nokia\Desktop\Automation_report"
#JSON_FILE = f"{base_path}/jenkins_results.json"
#base_path = r"C:\Users\palepall\OneDrive - Nokia\Desktop\Automation_report"
#JSON_FILE = f"{base_path}/jenkins_report.html"
OUTPUT_FOLDER = "data"
JSON_FILE = f"{OUTPUT_FOLDER}/jenkins_results.json"
HTML_FILE = f"{OUTPUT_FOLDER}/jenkins_report.html"



#JSON_FILE = f"{C:/Users/palepall/OneDrive - Nokia/Desktop/Automation_report}/jenkins_results.json"
#HTML_FILE = f"{C:/Users/palepall/OneDrive - Nokia/Desktop/Automation_report}/jenkins_report.html"
# =============================================


# ----- YOUR JOB LIST HERE --------
JENKINS_JOBS = [
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SnR_PM_ODR_Connections",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ASAP_Verficaiton",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ASON_CC2N",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ASON_S2N",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ASON_Verficaiton",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Alarm_Sync",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Cluster_Synch",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_CrossConn_Synch",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Equipment_Sync",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Ethernet_Port_Sync",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Full_Synch",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_LuMen_Synch",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_NE_Parametersync",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Ping_Node",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Port_Synch",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Start_Stop_Supervision",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Bulk_Trans_Sync",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_E2E",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_EPT",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_EQM_OCS",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ESM",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_FiberChar",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Fimrware_Validation",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_FTS",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_GMRE_NPA",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_GRI",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_L0_CP",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_L1_Long_Hop_Creation",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SnR_Classic_Loopback_Operation",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_MP_Verfication",
    #"job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_MRN",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_NETWORK_REPORT",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_ONE_MULTISERVICE",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_OTDR_TroubleShoot",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_OTN",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_PM_ODR_CXN",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_PM_ODR_NE",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_RestCall",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_RestGen",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Sanity",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_Service_State",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_UserManagement",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_WSO_Defrag",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_WSO_eSnR",
    "job/SNR_AUTOMATION/view/SnR-Classic/job/SNR_Classic_WSO_LO_CO"
]
# ---------------------------------


def fetch_job_data(job_path):
    auth = HTTPBasicAuth(JENKINS_USER, JENKINS_TOKEN)

    try:
        job_url = f"{JENKINS_BASE_URL}/{job_path}/api/json"
        job_res = requests.get(job_url, auth=auth, verify=False)
        job_res.raise_for_status()
        job_data = job_res.json()

        build_data = {}
        if job_data.get("lastSuccessfulBuild"):
            build_url = f"{JENKINS_BASE_URL}/{job_path}/lastSuccessfulBuild/api/json"
            build_res = requests.get(build_url, auth=auth, verify=False)
            build_res.raise_for_status()
            build_data = build_res.json()

        test_results = {"total": 0, "passed": 0, "failed": 0, "skipped": 0}

        if job_data.get("lastSuccessfulBuild"):
            test_url = f"{JENKINS_BASE_URL}/{job_path}/lastSuccessfulBuild/testReport/api/json"
            test_res = requests.get(test_url, auth=auth, verify=False)
            if test_res.ok:
                test_data = test_res.json()

                if "childReports" in test_data and len(test_data["childReports"]) > 0:
                    result = test_data["childReports"][0].get("result", {})
                    if all(k in result for k in ["passCount", "failCount", "skipCount"]):
                        test_results = {
                            "total": result["passCount"] + result["failCount"] + result["skipCount"],
                            "passed": result["passCount"],
                            "failed": result["failCount"],
                            "skipped": result["skipCount"]
                        }
                elif all(k in test_data for k in ["passCount", "failCount", "skipCount"]):
                    test_results = {
                        "total": test_data["passCount"] + test_data["failCount"] + test_data["skipCount"],
                        "passed": test_data["passCount"],
                        "failed": test_data["failCount"],
                        "skipped": test_data["skipCount"]
                    }

        owner = "System"
        for action in build_data.get("actions", []):
            if action.get("_class") == "hudson.model.CauseAction":
                causes = action.get("causes", [])
                if causes and causes[0].get("userId"):
                    owner = causes[0]["userId"]

        job_name = job_path.split("/")[-1]
        pass_percentage = round((test_results["passed"] / test_results["total"]) * 100, 2) if test_results["total"] else 0

        return {
            "job": job_name,
            "owner": owner,
            "total": test_results["total"],
            "passed": test_results["passed"],
            "failed": test_results["failed"],
            "skipped": test_results["skipped"],
            "passPercentage": pass_percentage,
            "status": build_data.get("result", "UNKNOWN"),
            "timestamp": datetime.fromtimestamp(build_data["timestamp"]/1000).strftime('%Y-%m-%d %H:%M:%S') if "timestamp" in build_data else "N/A",
            "duration": f"{int(build_data.get('duration', 0)/1000)}s"
        }

    except Exception as e:
        print("Error:", e)
        return {
            "job": job_path,
            "owner": "Unknown",
            "total": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "passPercentage": 0,
            "status": "ERROR",
            "timestamp": "N/A",
            "duration": "N/A"
        }


# ------------------------------------------------------------------
#       HTML REPORT GENERATOR
# ------------------------------------------------------------------
def generate_html(results):
    rows = ""
    for r in results:
        color = "#4CAF50" if r["failed"] == 0 else "#F44336"

        rows += f"""
        <tr>
            <td>{r['job']}</td>
            <td>{r['total']}</td>
            <td style="color:green">{r['passed']}</td>
            <td style="color:red">{r['failed']}</td>
            <td>{r['skipped']}</td>
            <td>{r['passPercentage']}%</td>
            <td>{r['timestamp']}</td>
            <td>{r['duration']}</td>
        </tr>
        """

    html_content = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial; }}
            table {{
                border-collapse: collapse;
                width: 100%;
            }}
            th, td {{
                border: 1px solid #ddd;
                padding: 8px;
            }}
            th {{
                background-color: #333;
                color: white;
            }}
            tr:nth-child(even) {{ background-color: #f2f2f2; }}
        </style>
    </head>
    <body>
        <h2>Jenkins Automation Report</h2>
        <table>
            <tr>
                <th>Job</th>
                <th>Total</th>
                <th>Passed</th>
                <th>Failed</th>
                <th>Skipped</th>
                <th>Pass %</th>
                <th>Timestamp</th>
                <th>Duration</th>
            </tr>
            {rows}
        </table>
    </body>
    </html>
    """

    with open(HTML_FILE, "w") as f:
        f.write(html_content)

    print("HTML Report saved:", HTML_FILE)
    return html_content


# ------------------------------------------------------------------
#               EMAIL SENDER (HTML body)
# ------------------------------------------------------------------
def send_email(html_body):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Classic Jenkins Automation Report"
    msg["From"] = EMAIL_SENDER
    msg["To"] = ", ".join(EMAIL_RECEIVERS)

    msg.attach(MIMEText(html_body, "html"))

    server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
    server.starttls()

    # IMPORTANT: Nokia SMTP does NOT support AUTH
    # So remove login:
    # server.login(EMAIL_SENDER, EMAIL_PASSWORD)

    server.sendmail(EMAIL_SENDER, EMAIL_RECEIVERS, msg.as_string())
    server.quit()

    print("Email sent successfully!")



# ------------------------------------------------------------------
#                       MAIN PROCESS
# ------------------------------------------------------------------
def main():
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    results = [fetch_job_data(job) for job in JENKINS_JOBS]

    with open(JSON_FILE, "w") as f:
        json.dump(results, f, indent=4)

    html = generate_html(results)
    # send_email(html)  # Disabled to merge with health check report email


if __name__ == "__main__":
    main()
