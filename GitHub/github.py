import requests
import json
import time
import zipfile
import os


# === please edit the section below ===

GITHUB_TOKEN = ''                               # Create a GitHub token (with full read access) and paste it here
ORG_NAME = ''                                   # Organization name (on GitHub)
REPOS = ['repo1', 'repo2']                      # A list of repos to audit (at least 1)
FROM_DATE = '2025-04-01T00:00:00Z'              # Y-M-D start date
TO_DATE = '2025-5-30T23:59:59Z'                 # Y-M-D end date
AUDITOR_EMAIL = 'orya.tzur@il.ey.com'           # EY auditor email address
COMPANY_NAME = ''                               # Your company name

# =====================================


HEADERS = {
    'Authorization': f'token {GITHUB_TOKEN}',
    'Accept': 'application/vnd.github+json'
}
BASE_URL = 'https://api.github.com'


def post_to_Workato():
    """
        Sends a zip file along with company and auditor details to the Workato audit API.

        Global Vars Required:
        - COMPANY_NAME: str, the name of the company to audit
        - AUDITOR_EMAIL: str, email address of the person performing the audit
    """
    url = "https://apim.workato.com/mikaely/audit-api-v1/script"

    headers = {
        "Accept": "application/zip",
        "API-TOKEN": "83259ba0960e75ffc522737331f7847a876dccb2577b2c702b5faab18c0ae093"
    }

    zip_file_path = 'github.zip'
    with open(zip_file_path, 'rb') as f:
        files = {'file': (zip_file_path.split('/')[-1], f, 'application/zip')}
        data = {
            "company": COMPANY_NAME,
            "email": AUDITOR_EMAIL
        }
        response = requests.post(url, headers=headers, files=files, data=data, verify=False)

    print("Status code:", response.status_code)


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


def get_prs(repo, owner):
    """
        Collects pull requests for a given repo that were merged within a date range.
        Includes review metadata and check run results.

        Args:
            repo (str): Repository name.
            owner (str): Organization or user who owns the repo.

        Returns:
            list[dict]: List of enriched pull request data.
    """
    all_prs = paginated_get(f'{BASE_URL}/repos/{owner}/{repo}/pulls', {'state': 'closed'})
    merged_prs = [pr for pr in all_prs if pr['merged_at'] and FROM_DATE <= pr['merged_at'] <= TO_DATE]
    result = []

    for pr in merged_prs:
        pr_number = pr['number']
        pr_sha = pr['head']['sha']
        pr_data = {
            'ID': pr['id'],
            'Title': pr['title'],
            'User': pr['user']['login'],
            'Reviews': [],
            'Requested Reviewers': [rev['login'] for rev in pr.get('requested_reviewers', [])],
            'Ref': pr['head']['ref'],
            'Created at': pr['created_at'],
            'Updated at': pr['updated_at'],
            'Closed at': pr['closed_at'],
            'Merged at': pr['merged_at'],
            'PR number': pr_number,
            'Owner': owner,
            'Repository': repo,
            'Sha': pr_sha,
            'Check runs': []
        }

        # Reviews
        review_url = f'{BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}/reviews'
        req = requests.get(review_url, headers=HEADERS).json()
        pr_data['Reviews'] = [
            {
                'login': rev['user']['login'] if rev.get('user') else None,
                'state': rev.get('state')
            }
            for rev in req if 'user' in rev and 'state' in rev
        ]

        # Check runs
        check_url = f'{BASE_URL}/repos/{owner}/{repo}/commits/{pr_sha}/check-runs'
        check_response = requests.get(check_url, headers={**HEADERS, 'Accept': 'application/vnd.github+json'})
        if check_response.status_code == 200:
            checks = check_response.json().get('check_runs', [])
            pr_data['Check runs'] = [c['conclusion'] for c in checks]

        result.append(pr_data)
        time.sleep(0.5)  # to avoid rate limiting
    return result


def pull_requests():
    """
        Gathers merged pull requests for all repositories listed in REPOS.

        Returns:
            list[dict]: List of merged pull request data for the org.
    """
    pull_data = []
    for repo in REPOS:
        print(f'Fetching PRs for {repo}...')
        pull_data.extend(get_prs(repo, ORG_NAME))
    return pull_data


def administration():
    """
        Retrieves GitHub organization users and their roles, including 2FA-disabled users.

        Returns:
            dict: Admins, members, and users without 2FA.
    """
    print('Fetching organization admins and members...')
    admins = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'role': 'admin'})
    members = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'role': 'member'})
    no_2fa = paginated_get(f'{BASE_URL}/orgs/{ORG_NAME}/members', {'filter': '2fa_disabled'})
    administration_data = {
        "admins": [a['login'] for a in admins],
        "members": [m['login'] for m in members],
        "2fa_disabled": [u['login'] for u in no_2fa]
    }
    return administration_data


def collaborators():
    """
        Fetches the list of collaborators for each repository in the organization.

        Returns:
            dict: Mapping of repo name to a list of collaborator usernames.
    """
    print('Fetching collaborators...')
    collaborators_dict = {}
    for repo in REPOS:
        url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/collaborators'
        collabs = paginated_get(url)
        collaborators_dict[repo] = [c['login'] for c in collabs]
    return collaborators_dict


def branch_protection():
    """
        Retrieves branch protection rules for all branches in each repository.

        Returns:
            dict: A nested dictionary mapping repo -> branch -> protection config or error message.
    """
    branch_protection_data = {}
    for repo in REPOS:
        print(f'Fetching branches for {repo}...')
        branches_url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/branches'
        branches_response = requests.get(branches_url, headers=HEADERS)

        if branches_response.status_code == 200:
            branch_protection_data[repo] = {}
            branches = branches_response.json()
            for branch in branches:
                branch_name = branch['name']
                protection_url = f'{BASE_URL}/repos/{ORG_NAME}/{repo}/branches/{branch_name}/protection'
                protection_response = requests.get(protection_url, headers=HEADERS)
                if protection_response.status_code == 200:
                    branch_protection_data[repo][branch_name] = protection_response.json()
                else:
                    branch_protection_data[repo][branch_name] = "No protection or access denied"
        else:
            branch_protection_data[repo] = "Could not retrieve branches"
    return branch_protection_data


def main():
    files = []

    # A code review was performed and documented within the pull request.
    with open('github sdlc pull requests.txt', 'w') as f:
        json.dump(pull_requests(), f, indent=2)
    files.append('github sdlc pull requests.txt')

    # The access to the GitHub organization and the GitHub repositories are restricted to authorized
    # personnel, based on pre-defined requirements and 2FA is enabled for the GitHub users.
    with open('github sdlc administration.txt', 'w') as f:
        json.dump(administration(), f, indent=2)
    files.append('github sdlc administration.txt')

    with open('github sdlc collaborators.txt', 'w') as f:
        json.dump(collaborators(), f, indent=2)
    files.append('github sdlc collaborators.txt')

    #Branch protection is enabled at least one branch per repository.
    with open('github sdlc branch protection.txt', 'w') as f:
        json.dump(branch_protection(), f, indent=2)
    files.append('github sdlc branch protection.txt')

    print('Creating github.zip...')
    with zipfile.ZipFile('github.zip', 'w') as zipf:
        for filename in files:
            zipf.write(filename)
            os.remove(filename)

    print('✅ Done. Output saved to github.zip')


if __name__ == '__main__':
    main()
    post_to_Workato()
