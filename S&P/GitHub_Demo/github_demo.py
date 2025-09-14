import requests
import json
import zipfile
import os
import io
from datetime import datetime
import hashlib
from parameters import *


HEADERS = {
    'Authorization': f'token {GITHUB_TOKEN}',
    'Accept': 'application/vnd.github+json'
}
BASE_URL = 'https://api.github.com'
API_URL = 'https://apim.workato.com/ey_il/audit-api-v1/script'
METADATA = {}

def post_request(app_name, zip_buffer):
    """
        Sends a zip file along with company and auditor details to the Workato audit API.

        Global Vars Required:
        - COMPANY_NAME: str, the name of the company to audit
        - AUDITOR_EMAIL: str, email address of the person performing the audit
    """

    def calculate_own_hash():
        file_path = os.path.abspath(__file__)
        with open(file_path, 'rb') as f:
            file_data = f.read()
        return hashlib.sha256(file_data).hexdigest()

    headers = {
        "Accept": "application/zip",
        "API-TOKEN": API_TOKEN
    }

    files = {
        'file': (f'{app_name}.zip', zip_buffer, 'application/zip')
    }
    data = {
        "company": COMPANY_NAME,
        "email": AUDITOR_EMAIL,
        "hash": calculate_own_hash(),
        "app_name": app_name
    }
    response = requests.post(API_URL, headers=headers, files=files, data=data, verify=False)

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


def add_metadata(app_name, filename, desc, query, inputs):
    """
        Adds metadata to the global METADATA dictionary for live tracking.
    """
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    METADATA[app_name][filename] = {
        "Attribute Desc": desc,
        "Queries": query,
        "Input Parameters": inputs,
        "Runtime": timestamp
    }


def paginated_get(url, params=None):
    """
        Helper function to fetch paginated API responses from GitHub.

        Args:
            url (str): Base API endpoint to query.
            params (dict, optional): Additional query parameters.

        Returns:
            list: Combined list of results across all pages.
    """
    results = []
    page = 1
    while True:
        response = requests.get(url, headers=HEADERS, params={**(params or {}), 'per_page': 100, 'page': page})
        if response.status_code != 200:
            print(f"Error fetching {url}: {response.status_code}")
            break
        data = response.json()
        if not data:
            break
        results.extend(data)
        page += 1
    return results


def administration(app_name, file_name, inputs):
    """
        Retrieves GitHub organization users and their roles, including 2FA-disabled users.

        Returns:
            dict: Admins, members, and users without 2FA.
    """
    print('Fetching organization admins and members...')
    queries = []
    admins = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'role': 'admin'})
    members = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'role': 'member'})
    no_2fa = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'filter': '2fa_disabled'})
    queries.append(f'{BASE_URL}/orgs/{ORG_NAME}/members')
    administration_data = {
        "admins": [{"login": a['login'], "id": a['id']} for a in admins],
        "members": [{"login": m['login'], "id": m['id']} for m in members],
        "2fa_disabled": [{"login": u['login'], "id": u['id']} for u in no_2fa]
    }
    add_metadata(app_name, file_name, 'Extracting the users and permissions at the Github level', queries, inputs)
    return administration_data


def collaborators(app_name, file_name, inputs):
    """
        Fetches the list of collaborators permissions and roles for each repository in the organization.

        Returns:
            dict: Mapping of repo name to a list of collaborator.
    """
    print('Fetching collaborators...')
    collaborators_dict = {}
    queries = []

    for repo in REPOS:
        print(f'Fetching collaborators for repo: {repo}')
        url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/collaborators'
        queries.append(url)
        collabs = paginated_get(url)
        repo_collaborators = []


        for c in collabs:
            repo_collaborators.append({
                "login": c['login'],
                "id": c['id'],
                "site_admin": c['site_admin'],
                "role": c['role_name'],
                "permission": c['permissions'],
            })

        collaborators_dict[repo] = repo_collaborators
    add_metadata(app_name, file_name, "Extracting user access and permissions at the repo level" ,
                 queries, inputs)
    return collaborators_dict


def branch_protection(app_name, file_name, inputs):
    """
        Retrieves branch protection rules for all branches in each repository.

        Returns:
            dict: A nested dictionary mapping repo -> branch -> protection config or error message.
    """
    branch_protection_data = {}
    branches_input = []
    queries = []

    for repo in REPOS:
        print(f'Fetching branches for {repo}...')
        branches_url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/branches'
        queries.append(branches_url)
        branches_response = requests.get(branches_url, headers=HEADERS)

        if branches_response.status_code == 200:
            branch_protection_data[repo] = {}
            branches = branches_response.json()
            for branch in branches:
                branch_name = branch['name']
                branches_input.append(branch_name)
                protection_url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/branches/{branch_name}/protection'
                queries.append(protection_url)
                protection_response = requests.get(protection_url, headers=HEADERS)
                if protection_response.status_code == 200:
                    branch_protection_data[repo][branch_name] = protection_response.json()
                else:
                    branch_protection_data[repo][branch_name] = "No protection"
        else:
            branch_protection_data[repo] = "Could not retrieve branches"

    add_metadata(app_name, file_name, "Extracting branch protection configuration details", queries, inputs)
    return branch_protection_data

def main():
    timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    app_name = f'{timestamp}_githubData'
    METADATA[app_name] = {}

    inputs = {
        'ORG_NAME': ORG_NAME,
        'REPOS': REPOS,
        'FROM_DATE': FROM_DATE,
        'TO_DATE': TO_DATE,
        'AUDITOR_EMAIL': AUDITOR_EMAIL,
        'COMPANY_NAME': COMPANY_NAME
    }

    print(f'Creating zip in memory...')

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zipf:
        zipf.writestr('github_sdlc_administration.txt',
                      json.dumps(administration(app_name, 'github_sdlc_administration.txt', inputs), indent=2))
        zipf.writestr('github_sdlc_collaborators.txt',
                      json.dumps(collaborators(app_name, 'github_sdlc_collaborators.txt', inputs), indent=2))
        zipf.writestr('github_sdlc_branch_protection.txt',
                      json.dumps(branch_protection(app_name, 'github_sdlc_branch_protection.txt', inputs), indent=2))
        zipf.writestr('metadata.txt', json.dumps(METADATA, indent=2))

    zip_buffer.seek(0)

    print('Done. Sending zip file from memory.')
    post_request(app_name, zip_buffer)



if __name__ == '__main__':
    main()
