"""Optional: show a finished repair as a real GitHub pull request. It never merges one."""

import base64

import httpx

from .config import setting
from .workspace import Workspace, git


def publish(workspace: Workspace, incident_id: str, title: str, body: str) -> str | None:
    """Push the broken code and the repair as two branches and open a pull request. None when not configured."""
    repo, token = setting("GITHUB_REPO"), setting("GITHUB_TOKEN")
    if not (repo and token):
        return None
    branch, base = f"patchproof/{incident_id.lower()}", f"incident/{incident_id.lower()}"
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    # Through the environment, so that the token is in no command line and no git config file.
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
           "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}", "GIT_TERMINAL_PROMPT": "0"}  # fmt: skip
    git(workspace.folder, "push", "-q", f"https://github.com/{repo}.git", f"main:refs/heads/{base}", f"{branch}:{branch}", env=env)
    response = httpx.post(
        f"https://api.github.com/repos/{repo}/pulls",
        json={"title": title, "body": body, "head": branch, "base": base},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["html_url"]
