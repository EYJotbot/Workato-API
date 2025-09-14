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
JIRA_URL = "https://jotbot.atlassian.net"
API_URL = "https://apim.workato.com/ey_il/audit-api-v1/script"

def calculate_own_hash():
    """Return SHA256 of this script file."""
    with open(__file__, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def add_metadata(app_name, filename, desc, query, inputs):
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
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
    response = requests.post(API_URL, headers=headers, files=files, data=data)

    if response.status_code == 200:
        print("✅ Success! The data has been sent successfully.")
    elif response.status_code == 400:
        print("⚠️ Bad Request. There might be an issue with the data sent.")
    elif response.status_code == 401:
        print("🔒 Unauthorized. Check your API token or authentication.")
    elif response.status_code == 403:
        print("🚫 Forbidden. You might not have permission.")
    elif response.status_code == 404:
        print("❓ Not Found. The endpoint might be wrong.")
    elif response.status_code == 500:
        print("💥 Server Error. Something went wrong on the server side.")
    else:
        print("ℹ️ Unexpected status code. Check the response for more details.")


def get_released_versions():
    url = f"{JIRA_URL}/rest/api/2/project/{PROJECT_KEY}/versions"
    auth = (JIRA_USER, JIRA_TOKEN)
    headers = {"Accept": "application/json"}
    r = requests.get(url, auth=auth, headers=headers)
    r.raise_for_status()
    versions = r.json()

    return [ { "name": v.get("name"),
               "id": v.get("id"),
               "released": v.get("released"),
               "releaseDate": v.get("releaseDate"),
               "description": v.get("description"),
               "startDate": v.get("startDate")
               } for v in versions if v.get("released") ]


def filter_by_date(versions):
    def parse(date_str):
        try:
            return datetime.strptime(date_str, "%Y-%m-%d")
        except Exception:
            return None

    start = parse(START_DATE)
    end = parse(END_DATE)

    filtered = []
    i = 1
    for v in versions:
        d = parse(v.get("releaseDate"))
        if d and (not start or d >= start) and (not end or d <= end):
            v["count"] = i
            i += 1
            filtered.append(v)
    return filtered


def create_sample(versions):
    total = len(versions)
    if total < 5:
        return versions
    sample_size = min(max(math.ceil(total * 0.10), 5), 25)
    return random.sample(versions, sample_size)


if __name__ == "__main__":
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    app_name = f"{timestamp}_Jira_Releases"
    METADATA[app_name] = {}

    inputs = {
        "PROJECT_KEY": PROJECT_KEY,
        "FROM_DATE": START_DATE,
        "TO_DATE": END_DATE,
        "AUDITOR_EMAIL": AUDITOR_EMAIL,
        "COMPANY_NAME": COMPANY_NAME
    }

    versions = get_released_versions()
    filtered = filter_by_date(versions)

    add_metadata(app_name, "s&p_jira_4.2_full_population",
                 "All released versions within date range",
                 [f"{JIRA_URL}/rest/api/2/project/{PROJECT_KEY}/versions"],
                 inputs)

    sampled = create_sample(filtered)
    add_metadata(app_name, "s&p_jira_4.2_sampled_population.json",
                 "Sampled subset of released versions",
                 [],
                 inputs)
    filtered = [
        {"count": item.get("count"), "id": item.get("id"), "releaseDate": item.get("releaseDate")}
        for item in filtered
    ]

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr("s&p_jira_4.2_full_population.json", json.dumps(filtered, indent=2))
        zipf.writestr("s&p_jira_4.2_sampled_population.json", json.dumps(sampled, indent=2))
        zipf.writestr("metadata.json", json.dumps(METADATA, indent=2))
    zip_buffer.seek(0)

    post_request(app_name, zip_buffer)