import requests
import json
import math
import random
import io
import zipfile
import hashlib
from datetime import datetime
from parameters import *


API_URL = "https://apim.workato.com/ey_il/audit-api-v1/script"
HEADERS = {"Authorization": f"token {GITHUB_TOKEN}"}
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


def get_all_merged_prs(repo, start_date, end_date):
    prs = []
    page = 1
    per_page = 100

    while True:
        url = (
            f"{GITHUB_URL}/repos/{ORG}/{repo}/pulls"
            f"?state=closed&per_page={per_page}&page={page}&sort=created&direction=asc"
        )
        r = requests.get(url, headers=HEADERS)
        r.raise_for_status()
        data = r.json()
        if not data:
            break

        for pr in data:
            if pr.get("merged_at") and start_date <= pr["merged_at"] <= end_date:
                prs.append(pr)

        page += 1

    return prs


def get_reviews(repo, pr_number):
    url = f"{GITHUB_URL}/repos/{ORG}/{repo}/pulls/{pr_number}/reviews"
    r = requests.get(url, headers=HEADERS)
    r.raise_for_status()
    return r.json()


def main():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    app_name = f"{timestamp}_Github_Pull_Requests"
    METADATA[app_name] = {}

    inputs = {
        "ORG": ORG,
        "REPOS": REPOS,
        "START_DATE": START_DATE,
        "END_DATE": END_DATE,
        "COMPANY_NAME": COMPANY_NAME,
        "AUDITOR_EMAIL": AUDITOR_EMAIL
    }

    full_population = []
    sampled_population = []
    counter = 1

    for repo in REPOS:
        prs = get_all_merged_prs(repo, START_DATE, END_DATE)
        for pr in prs:
            full_population.append({
                "Count": counter,
                "Number": pr["number"],
                "Title": pr["title"],
                "Repository": repo
            })
            counter += 1

    add_metadata(app_name, "full_population.json",
                 "All merged PRs within date range",
                 [f"{GITHUB_URL}/repos/{{ORG}}/{{repo}}/pulls"], inputs)

    total = len(full_population)
    if total < 5:
        sample_size = total
    else:
        sample_size = max(5, min(25, math.ceil(total * 0.1)))

    sample_prs = random.sample(full_population, sample_size) if sample_size > 0 else []

    for pr_entry in sample_prs:
        repo = pr_entry["Repository"]
        pr_number = pr_entry["Number"]
        count = pr_entry["Count"]

        r = requests.get(f"{GITHUB_URL}/repos/{ORG}/{repo}/pulls/{pr_number}", headers=HEADERS)
        r.raise_for_status()
        pr_data = r.json()

        reviews = get_reviews(repo, pr_number)
        approvers = [r["user"]["login"] for r in reviews if r["state"] == "APPROVED"]

        test_passed = (pr_data["base"]["ref"] == "master" and len(approvers) > 0)

        sampled_population.append({
            "Count": count,
            "ID": pr_data["id"],
            "Number": pr_data["number"],
            "Title": pr_data["title"],
            "Body": pr_data.get("body"),
            "URL": pr_data["html_url"],
            "State": pr_data["state"],
            "Source Branch": pr_data["head"]["ref"],
            "Target Branch": pr_data["base"]["ref"],
            "Source Repo": pr_data["head"]["repo"]["full_name"] if pr_data["head"]["repo"] else None,
            "Target Repo": pr_data["base"]["repo"]["full_name"] if pr_data["base"]["repo"] else None,
            "Author": pr_data["user"]["login"],
            "Assignees": [a["login"] for a in pr_data.get("assignees", [])],
            "Approvers": approvers,
            "Merged By": pr_data.get("merged_by", {}).get("login") if pr_data.get("merged_by") else None,
            "Created At (UTC)": pr_data["created_at"],
            "Updated At (UTC)": pr_data["updated_at"],
            "Merged At (UTC)": pr_data["merged_at"],
            "Test Passed": test_passed
        })

    add_metadata(app_name, "sampled_PRs.json",
                 "Sampled subset of PRs with details & approvals",
                 [f"{GITHUB_URL}/repos/{{ORG}}/{{repo}}/pulls/{{number}}",
                  f"{GITHUB_URL}/repos/{{ORG}}/{{repo}}/pulls/{{number}}/reviews"], inputs)

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr("full_population.json", json.dumps(full_population, indent=2, ensure_ascii=False))
        zipf.writestr("sampled_PRs.json", json.dumps(sampled_population, indent=2, ensure_ascii=False))
        zipf.writestr("metadata.json", json.dumps(METADATA, indent=2))
    zip_buffer.seek(0)

    post_request(app_name, zip_buffer)


if __name__ == "__main__":
    main()