import requests
import json
import io
import zipfile
import hashlib
from datetime import datetime
from parameters import *

BASE_URL = f"https://{FRESHSERVICE_DOMAIN}/api/v2"
API_URL = "https://apim.workato.com/ey_il/audit-api-v1/script"
AUTH = (API_KEY, "X")
METADATA = {}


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
    resp = requests.post(API_URL, headers=headers, files=files, data=data, verify=False)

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


def fetch(endpoint):
    url = f"{BASE_URL}{endpoint}"
    response = requests.get(url, auth=AUTH)
    response.raise_for_status()
    return response.json()


def get_change_ticket(change_id):
    return fetch(f"/changes/{change_id}")["change"]


def get_issue(ticket_id):
    return fetch(f"/tickets/{ticket_id}")


def get_issue_activities(ticket_id):
    return fetch(f"/tickets/{ticket_id}/activities")


def get_approvals(change_id):
    return fetch(f"/changes/{change_id}/approvals")["approvals"]


def get_release(release_id):
    return fetch(f"/releases/{release_id}")


def get_releases():
    return fetch("/releases")


def main():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    app_name = f"{timestamp}_Zodia_Freshservice"
    METADATA[app_name] = {}

    inputs = {
        "CHANGES_IDS": CHANGES_IDS,
        "TICKETS_IDS": TICKETS_IDS,
        "RELEASES_IDS": RELEASES_IDS,
        "COMPANY_NAME": COMPANY_NAME,
        "AUDITOR_EMAIL": AUDITOR_EMAIL
    }

    all_changes, all_tickets, all_releases = [], [], []

    # --- CHANGES ---
    for change_id in CHANGES_IDS:
        change = get_change_ticket(change_id)
        change_data = {
            "id": change_id,
            "title": change.get("subject"),
            "description": change.get("description_text"),
            "implementation_plan_documented": bool(change.get("implementation_plan")),
            "QA_testing_documented": bool(change.get("qa_or_testing_evidence")),
            "post_change_validation_documented": bool(change.get("post_change_validation_documented")),
            "approvals": get_approvals(change_id)
        }

        # Related releases
        releases = get_releases().get("releases", [])
        for release in releases:
            if change_id in release.get("associated_change_ids", []):
                change_data.setdefault("related_releases", []).append(release)

        all_changes.append(change_data)

    add_metadata(app_name, "zodia_freshservice_changes.json",
                 "Change tickets with approvals and related releases",
                 [f"{BASE_URL}/changes/{{id}}", f"{BASE_URL}/changes/{{id}}/approvals", f"{BASE_URL}/releases"],
                 inputs)

    # --- ISSUES ---
    for ticket_id in TICKETS_IDS:
        ticket = get_issue(ticket_id)
        ticket_data = {
            "id": ticket_id,
            "created_time": ticket["ticket"]["created_at"],
            "first_response_due": ticket["ticket"]["fr_due_by"],
        }

        activities = get_issue_activities(ticket_id)
        resolved_time = None
        for activity in activities["activities"]:
            if "set Status as Resolved" in activity["content"]:
                resolved_time = activity["created_at"]
                break
        ticket_data["resolved_time"] = resolved_time
        all_tickets.append(ticket_data)

    add_metadata(app_name, "zodia_freshservice_issues.json",
                 "Tickets with created, response and resolved time",
                 [f"{BASE_URL}/tickets/{{id}}", f"{BASE_URL}/tickets/{{id}}/activities"],
                 inputs)

    # --- RELEASES ---
    for release_id in RELEASES_IDS:
        release = get_release(release_id)
        release_data = {
            "id": release_id,
            "test_plan": release['release']['planning_fields']['test_plan']['description_text']
            if release['release']['planning_fields'].get('test_plan') else None
        }
        all_releases.append(release_data)

    add_metadata(app_name, "zodia_freshservice_releases.json",
                 "Releases with test plan info",
                 [f"{BASE_URL}/releases/{{id}}"],
                 inputs)

    # --- Build in-memory zip ---
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr("zodia_freshservice_changes.json", json.dumps(all_changes, indent=2, ensure_ascii=False))
        zipf.writestr("zodia_freshservice_issues.json", json.dumps(all_tickets, indent=2, ensure_ascii=False))
        zipf.writestr("zodia_freshservice_releases.json", json.dumps(all_releases, indent=2, ensure_ascii=False))
        zipf.writestr("metadata.json", json.dumps(METADATA, indent=2))
    zip_buffer.seek(0)

    local_zip_path = f"{app_name}.zip"
    with open(local_zip_path, "wb") as f:
        f.write(zip_buffer.getvalue())

    post_request(app_name, zip_buffer)


if __name__ == "__main__":
    main()
