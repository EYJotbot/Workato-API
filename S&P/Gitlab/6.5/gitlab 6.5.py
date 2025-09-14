import requests
import json
import math
import io
import zipfile
import hashlib
from datetime import datetime
from parameters_6_5 import *
import random


HEADERS = {"PRIVATE-TOKEN": GITLAB_TOKEN}
API_URL = "https://apim.workato.com/ey_il/audit-api-v1/script"
METADATA = {}


def calculate_own_hash():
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
        print("⚠️ Bad Request.")
    elif resp.status_code == 401:
        print("🔒 Unauthorized.")
    elif resp.status_code == 403:
        print("🚫 Forbidden.")
    elif resp.status_code == 404:
        print("❓ Not Found.")
    elif resp.status_code == 500:
        print("💥 Server Error.")
    else:
        print("ℹ️ Unexpected response:", resp.status_code, resp.text)


def get_all_merged_mrs(project_id, start_date, end_date):
    mrs = []
    page = 1
    per_page = 100
    while True:
        url = (
            f"{GITLAB_URL}/projects/{project_id}/merge_requests"
            f"?state=merged&per_page={per_page}&page={page}&order_by=created_at&sort=asc"
            f"&created_after={start_date}&created_before={end_date}"
        )
        r = requests.get(url, headers=HEADERS)
        r.raise_for_status()
        data = r.json()
        if not data:
            break
        for mr in data:
            if mr.get("merged_at") and start_date <= mr["merged_at"] <= end_date:
                mrs.append(mr)
        page += 1
    return mrs


def get_approvals(project_id, mr_iid):
    url = f"{GITLAB_URL}/projects/{project_id}/merge_requests/{mr_iid}/approvals"
    r = requests.get(url, headers=HEADERS)
    r.raise_for_status()
    return r.json()


def main():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    app_name = f"{timestamp}_Gitlab_Merge_Requests"
    METADATA[app_name] = {}

    inputs = {
        "ORG_ID": ORG_ID,
        "REPO_IDS": REPO_IDS,
        "START_DATE": START_DATE,
        "END_DATE": END_DATE,
        "COMPANY_NAME": COMPANY_NAME,
        "AUDITOR_EMAIL": AUDITOR_EMAIL
    }

    full_population = []
    sampled_population = []
    counter = 1

    for repo_id in REPO_IDS:
        mrs = get_all_merged_mrs(repo_id, START_DATE, END_DATE)
        for mr in mrs:
            full_population.append({
                "Count": counter,
                "IID": mr["iid"],
                "Title": mr["title"],
                "Repository ID": repo_id
            })
            counter += 1

    add_metadata(app_name, "full_population.json",
                 "All merged merge requests within date range",
                 [f"{GITLAB_URL}/projects/{{id}}/merge_requests"], inputs)

    total = len(full_population)
    if total < 5:
        sample_size = total
    else:
        sample_size = max(5, min(25, int(math.ceil(total * 0.1))))

    sample_mrs = random.sample(full_population, sample_size) if sample_size > 0 else []

    for mr_entry in sample_mrs:
        repo_id = mr_entry["Repository ID"]
        mr_id = mr_entry["IID"]
        count = mr_entry["Count"]

        r = requests.get(f"{GITLAB_URL}/projects/{repo_id}/merge_requests/{mr_id}", headers=HEADERS)
        r.raise_for_status()
        mr_data = r.json()

        approvals = get_approvals(repo_id, mr_data["iid"])
        approvers = approvals.get("approved_by", []) or []
        approver_usernames = [a["user"]["username"] for a in approvers]

        test_passed = (mr_data["target_branch"] == "master" and len(approvers) > 0)

        sampled_population.append({
            "Count": count,
            "ID": mr_data["id"],
            "Title": mr_data["title"],
            "Description": mr_data.get("description"),
            "MR IID": mr_data["iid"],
            "URL": mr_data["web_url"],
            "State": mr_data["state"],
            "Source Branch": mr_data["source_branch"],
            "Target Branch": mr_data["target_branch"],
            "Source Project ID": mr_data["source_project_id"],
            "Target Project ID": mr_data["target_project_id"],
            "Author": mr_data["author"]["name"],
            "Author Username": mr_data["author"]["username"],
            "Assignees": [a["name"] for a in mr_data.get("assignees", [])],
            "Assignee Usernames": [a["username"] for a in mr_data.get("assignees", [])],
            "Approvers": [a["user"]["name"] for a in approvers],
            "Approver Usernames": approver_usernames,
            "Merged User": mr_data.get("merged_by", {}).get("name"),
            "Merged Username": mr_data.get("merged_by", {}).get("username"),
            "Created At (UTC)": mr_data["created_at"],
            "Updated At (UTC)": mr_data["updated_at"],
            "Test Passed": test_passed
        })

    add_metadata(app_name, "sampled_MRs.json",
                 "Sampled 10% of merge requests with details & approvals",
                 [f"{GITLAB_URL}/projects/{{id}}/merge_requests/{{iid}}",
                  f"{GITLAB_URL}/projects/{{id}}/merge_requests/{{iid}}/approvals"], inputs)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr("full_population.json", json.dumps(full_population, indent=2, ensure_ascii=False))
        zipf.writestr("sampled_MRs.json", json.dumps(sampled_population, indent=2, ensure_ascii=False))
        zipf.writestr("metadata.json", json.dumps(METADATA, indent=2))
    zip_buffer.seek(0)

    post_request(app_name, zip_buffer)


if __name__ == "__main__":
    main()
