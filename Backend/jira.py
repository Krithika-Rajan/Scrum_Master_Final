import os
import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP, Context as MCPContext
from fastmcp.server.dependencies import get_http_headers
from typing import Optional, Dict, List, Any

load_dotenv()

mcp = FastMCP("jira-mcp-server")

TOKEN_SERVICE_URL = os.getenv("TOKEN_SERVICE_URL", "http://localhost:8000")
TOKEN_SERVICE_API_KEY = os.getenv("TOKEN_SERVICE_API_KEY", "scrummaster123")
JIRA_MCP_HOST = os.getenv("JIRA_MCP_HOST", "0.0.0.0")
JIRA_MCP_PORT = int(os.getenv("JIRA_MCP_PORT", 3000))


# ----------------------------------------------------
# Helpers
# ----------------------------------------------------

def jira_api_base(cloud_id: str) -> str:
    return f"https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3"


def fetch_token_from_service() -> Dict[str, Any]:
    resp = httpx.get(
        f"{TOKEN_SERVICE_URL.rstrip('/')}/get-token",
        params={"provider": "jira"},
        headers={"x-api-key": TOKEN_SERVICE_API_KEY},
        timeout=10.0
    )
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list) and data:
        return data[0]
    raise ValueError("No Jira token found in local token storage.")


def get_jira_auth() -> Dict[str, str]:
    """Priority:
       1. Headers (preferred)
       2. token service fallback"""
    headers = get_http_headers()

    access = headers.get("x-user-jira-access-token")
    cloud = headers.get("x-user-jira-cloud-id")

    if access and cloud:
        return {"access_token": access, "cloud_id": cloud}

    entry = fetch_token_from_service()
    return {
        "access_token": entry["access_token"],
        "cloud_id": entry["cloud_id"]
    }


def find_account_id(query: str, auth: Dict[str, str]) -> Optional[str]:
    base = jira_api_base(auth["cloud_id"])
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    try:
        r = httpx.get(
            f"{base}/user/search",
            params={"query": query},
            headers=headers,
            timeout=10.0
        )
        r.raise_for_status()
        users = r.json()
        if users:
            return users[0].get("accountId")
    except:
        return None

    return None


# ----------------------------------------------------
#     MCP Tools
# ----------------------------------------------------

@mcp.tool()
def jira_list_projects(ctx: MCPContext = None) -> Dict[str, Any]:
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])
        headers = {"Authorization": f"Bearer {auth['access_token']}"}

        r = httpx.get(f"{base}/project", headers=headers)
        r.raise_for_status()

        return {"success": True, "projects": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_search_issues(jql: str, max_results: int = 50, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        headers = {"Authorization": f"Bearer {auth['access_token']}"}
        r = httpx.get(
            f"{base}/search",
            params={"jql": jql, "maxResults": max_results},
            headers=headers
        )
        r.raise_for_status()
        return {"success": True, "result": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_get_issue(issue_key: str, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        r = httpx.get(
            f"{base}/issue/{issue_key}",
            headers={"Authorization": f"Bearer {auth['access_token']}"}
        )
        r.raise_for_status()
        return {"success": True, "issue": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_add_comment(issue_key: str, comment: str, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        r = httpx.post(
            f"{base}/issue/{issue_key}/comment",
            headers={
                "Authorization": f"Bearer {auth['access_token']}",
                "Content-Type": "application/json"
            },
            json={"body": comment}
        )
        r.raise_for_status()
        return {"success": True, "comment": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_get_transitions(issue_key: str, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        r = httpx.get(
            f"{base}/issue/{issue_key}/transitions",
            headers={"Authorization": f"Bearer {auth['access_token']}"}
        )
        r.raise_for_status()
        return {"success": True, "transitions": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_transition_issue(issue_key: str, transition_id: str, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        r = httpx.post(
            f"{base}/issue/{issue_key}/transitions",
            headers={
                "Authorization": f"Bearer {auth['access_token']}",
                "Content-Type": "application/json"
            },
            json={"transition": {"id": transition_id}}
        )
        r.raise_for_status()
        return {"success": True, "result": r.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_assign_issue(issue_key: str, assignee: str, ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        account_id = find_account_id(assignee, auth)
        if not account_id:
            return {"success": False, "error": "User not found"}

        r = httpx.put(
            f"{base}/issue/{issue_key}",
            headers={
                "Authorization": f"Bearer {auth['access_token']}",
                "Content-Type": "application/json"
            },
            json={"fields": {"assignee": {"accountId": account_id}}}
        )
        r.raise_for_status()
        return {"success": True, "updated": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@mcp.tool()
def jira_update_issue(issue_key: str, summary: Optional[str] = None,
                      description: Optional[str] = None,
                      priority: Optional[str] = None,
                      ctx: MCPContext = None):
    try:
        auth = get_jira_auth()
        base = jira_api_base(auth["cloud_id"])

        update_fields = {}
        if summary: update_fields["summary"] = summary
        if description: update_fields["description"] = description
        if priority: update_fields["priority"] = {"name": priority}

        r = httpx.put(
            f"{base}/issue/{issue_key}",
            headers={
                "Authorization": f"Bearer {auth['access_token']}",
                "Content-Type": "application/json"
            },
            json={"fields": update_fields}
        )
        r.raise_for_status()
        return {"success": True, "updated": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ----------------------------------------------------
# Run MCP server
# ----------------------------------------------------
if __name__ == "__main__":
    host = os.getenv("JIRA_MCP_HOST", "0.0.0.0")
    port = int(os.getenv("JIRA_MCP_PORT", 3000))
    print(f"[jira.py] running MCP server on {host}:{port} (transport=sse)")
    mcp.run(transport="sse", host=host, port=port)

