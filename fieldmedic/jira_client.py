"""Minimal JIRA integration (Cloud REST API v3, no dependencies).

Environment variables required:
  JIRA_BASE_URL   e.g. https://yourteam.atlassian.net
  JIRA_EMAIL      the account email
  JIRA_API_TOKEN  API token from id.atlassian.com

Optional:
  JIRA_JQL        query used by poll(). Default: tickets labeled 'fieldmedic'
                  in status 'To Do', oldest first.
"""

import base64
import json
import os
import urllib.parse
import urllib.request

DEFAULT_JQL = 'labels = "fieldmedic" AND status = "To Do" ORDER BY created ASC'


def _config() -> tuple[str, str]:
    base = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_API_TOKEN", "")
    if not (base and email and token):
        raise SystemExit(
            "JIRA is not configured. Set JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN."
        )
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    return base, auth


def _get(path: str) -> dict:
    base, auth = _config()
    req = urllib.request.Request(
        base + path,
        headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _adf_to_text(node) -> str:
    """Flatten Atlassian Document Format (or plain text) to plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    parts = []
    if isinstance(node, dict):
        if node.get("type") == "text":
            parts.append(node.get("text", ""))
        for child in node.get("content", []) or []:
            parts.append(_adf_to_text(child))
        if node.get("type") in {"paragraph", "heading", "listItem"}:
            parts.append("\n")
    elif isinstance(node, list):
        parts.extend(_adf_to_text(n) for n in node)
    return "".join(parts)


def fetch_issue(key: str) -> str:
    """Fetch one ticket and return it as a requirement text block."""
    issue = _get(f"/rest/api/3/issue/{urllib.parse.quote(key)}?fields=summary,description")
    fields = issue.get("fields", {})
    summary = fields.get("summary", "")
    description = _adf_to_text(fields.get("description")).strip()
    text = f"[{key}] {summary}"
    if description:
        text += f"\n\n{description}"
    return text


def poll(jql: str | None = None, max_results: int = 5) -> list[tuple[str, str]]:
    """Return [(key, requirement_text)] for tickets matching the JQL."""
    query = jql or os.environ.get("JIRA_JQL") or DEFAULT_JQL
    data = _get(
        "/rest/api/3/search/jql?jql=" + urllib.parse.quote(query)
        + f"&maxResults={max_results}&fields=summary,description"
    )
    results = []
    for issue in data.get("issues", []):
        key = issue["key"]
        fields = issue.get("fields", {})
        text = f"[{key}] {fields.get('summary', '')}"
        description = _adf_to_text(fields.get("description")).strip()
        if description:
            text += f"\n\n{description}"
        results.append((key, text))
    return results
