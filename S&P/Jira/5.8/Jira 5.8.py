import requests
import json
import math
import random
import io
import zipfile
import hashlib
from datetime import datetime
from parameters import *

METADATA = {}
API_URL = "https://apim.workato.com/ey_il/audit-api-v1/script"
JQL = (f'project="{PROJECT}" AND textfields ~ "INSERT INTO usr.FirmGroupValidIP" AND status="Done" '
       f'AND created >= "{START_DATE}" AND created <= "{END_DATE}" AND summary !~ "UAT"')

def calculate_own_hash():
    """Return SHA256 of this script file."""
    with open(__file__, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def add_metadata(app_name, filename, desc, query, inputs):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    METADATA[app_name][filename] = {
        "Attribute Desc": desc,
        "Queries": query,
        "Input Parameters": inputs,
        "Runtime": timestamp
    }


def post_request(app_name, zip_buffer):
    headers = {
        "Accept": "application/zip",
        "API-TOKEN": API_TOKEN
    }
    files = {
        "file": (f"{app_name}.zip", zip_buffer, "application/zip")
    }
    data = {
        "company": COMPANY_NAME,
        "email": AUDITOR_EMAIL,
        "hash": calculate_own_hash(),
        "app_name": app_name
    }
    resp = requests.post(API_URL, headers=headers, files=files, data=data)

    if resp.status_code == 200:
        print("✅ Success! Data sent successfully.")
    elif resp.status_code == 400:
        print("⚠️ Bad Request. Check the data sent.")
    elif resp.status_code == 401:
        print("🔒 Unauthorized. Check API token.")
    elif resp.status_code == 403:
        print("🚫 Forbidden. Permission denied.")
    elif resp.status_code == 404:
        print("❓ Not Found. Wrong endpoint?")
    elif resp.status_code == 500:
        print("💥 Server Error.")
    else:
        print("ℹ️ Unexpected response:", resp.status_code, resp.text)


def fetch_issues():
    auth = (JIRA_USER, JIRA_TOKEN)
    headers = {"Accept": "application/json"}
    all_issues = []
    start_at = 0
    max_results = 1000

    while True:
        params = {
            "jql": JQL,
            "startAt": start_at,
            "maxResults": max_results,
            "fields": "*all"
        }
        resp = requests.get(f"{JIRA_URL}/rest/api/3/search",
                            headers=headers, params=params, auth=auth)
        resp.raise_for_status()
        data = resp.json()
        issues = data.get("issues", [])
        all_issues.extend(issues)

        total = data.get("total", 0)
        if start_at + max_results >= total:
            break
        start_at += max_results
    return all_issues


def build_full_population(all_issues):
    population = []
    for idx, issue in enumerate(all_issues, start=1):
        fields = issue.get("fields", {})
        population.append({
            "Count": idx,
            "Key": issue.get("key", ""),
            "Status": fields.get("status", {}).get("name", "")
        })
    return population


def build_sample(all_issues):
    pop_size = len(all_issues)
    if pop_size == 0:
        return []

    sample_size = min(max(5, int(math.ceil(pop_size * 0.1))), 25)
    sample_size = min(sample_size, pop_size)
    sample_issues = random.sample(all_issues, sample_size)

    sample_population = []
    for idx, issue in enumerate(sample_issues, start=1):
        fields = issue.get("fields", {})
        project = fields.get("project", {}) or {}
        assignee = fields.get("assignee") or {}
        reporter = fields.get("reporter") or {}
        creator = fields.get("creator") or {}

        sample_population.append({
            "Count": idx,
            "Summary": fields.get("summary", ""),
            "Issue key": issue.get("key", ""),
            "Issue id": issue.get("id", ""),
            "Issue Type": fields.get("issuetype", {}).get("name", ""),
            "Status": fields.get("status", {}).get("name", ""),
            "Project key": project.get("key", ""),
            "Project name": project.get("name", ""),
            "Project type": project.get("projectTypeKey", ""),
            "Project lead": project.get("lead", {}).get("displayName", "") if project.get("lead") else "",
            "Project lead id": project.get("lead", {}).get("accountId", "") if project.get("lead") else "",
            "Project description": project.get("description", ""),
            "Project url": project.get("self", ""),
            "Priority": fields.get("priority", {}).get("name", ""),
            "Resolution": fields.get("resolution", {}).get("name", ""),
            "Assignee": assignee.get("displayName", ""),
            "Assignee Id": assignee.get("accountId", ""),
            "Reporter": reporter.get("displayName", ""),
            "Reporter Id": reporter.get("accountId", ""),
            "Creator": creator.get("displayName", ""),
            "Creator Id": creator.get("accountId", ""),
            "Created": fields.get("created", ""),
            "Updated": fields.get("updated", ""),
            "Last Viewed": fields.get("lastViewed", ""),
            "Resolved": fields.get("resolutiondate", ""),
            "Due date": fields.get("duedate", "")
        })
    return sample_population


if __name__ == "__main__":
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    app_name = f"{timestamp}_Jira_IP_Whitelisting"
    METADATA[app_name] = {}

    inputs = {
        "JQL": JQL,
        "AUDITOR_EMAIL": AUDITOR_EMAIL,
        "COMPANY_NAME": COMPANY_NAME,
        "START_DATE": START_DATE,
        "END_DATE": END_DATE
    }

    issues = fetch_issues()
    full_population = build_full_population(issues)

    add_metadata(app_name, "s&p_jira_5.8_full_population.json",
                 "All issues returned by JQL",
                 [f"{JIRA_URL}/rest/api/3/search"],
                 inputs)

    sample_population = build_sample(issues)
    add_metadata(app_name, "s&p_jira_5.8_sampled_tickets.json",
                 "Sample 10% of issues with full data",
                 [f"{JIRA_URL}/rest/api/3/search"],
                 inputs)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr("s&p_jira_5.8_full_population.json", json.dumps(full_population, indent=2, ensure_ascii=False))
        zipf.writestr("s&p_jira_5.8_sampled_tickets.json", json.dumps(sample_population, indent=2, ensure_ascii=False))
        zipf.writestr("metadata.json", json.dumps(METADATA, indent=2))
    zip_buffer.seek(0)

    post_request(app_name, zip_buffer)