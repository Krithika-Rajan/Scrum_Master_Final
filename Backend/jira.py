"""
jira.py

FastMCP server for Jira operations.
This version reads Jira OAuth tokens (access_token + cloud_id) from a local
`tokens.json` file instead of request headers.

Place a `tokens.json` next to this file with the structure shown in the user's
prompt. The module will pick the first entry where `provider` == "jira".

Run: python jira.py

"""
from fastmcp import FastMCP, Context as MCPContext
from atlassian import Jira
from typing import Optional, Dict, List, Any
from pathlib import Path
import json
import os
from datetime import datetime

# Initialize FastMCP server
mcp = FastMCP("jira-mcp-server")

def load_jira_token(tokens_path: Optional[str] = None) -> Dict[str, Any]:
    """Load tokens.json and return the first Jira provider entry.

    Raises ValueError if no suitable jira provider entry is found.
    """
    if tokens_path is None:
        tokens_path = "tokens.json"
    tokens_file = Path(tokens_path)
    if not tokens_file.exists():
        raise ValueError(f"tokens file not found: {tokens_file.resolve()}")

    with tokens_file.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("tokens.json must contain a JSON array of token objects")

    for entry in data:
        if not isinstance(entry, dict):
            continue
        if entry.get("provider") == "jira":
            return entry

    raise ValueError("No entry with provider == 'jira' found in tokens.json")


def get_jira_client_from_tokens(tokens_path: Optional[str] = None) -> Jira:
    """Create a Jira client using tokens loaded from tokens.json.

    The tokens.json entry is expected to have at least:
      - access_token
      - cloud_id

    Optional helpful fields: expires_at (ISO string), raw (original token response)
    """
    entry = load_jira_token(tokens_path)

    access_token = entry.get("access_token")
    cloud_id = entry.get("cloud_id") or (entry.get("raw") or {}).get("cloud_id")

    if not access_token or not cloud_id:
        raise ValueError("tokens.json jira entry must include 'access_token' and 'cloud_id'")

    # Check expiry if provided
    expires_at = entry.get("expires_at")
    if expires_at:
        try:
            # Support both naive and timezone-aware ISO formats
            expiry_dt = datetime.fromisoformat(expires_at)
            if expiry_dt < datetime.now(expiry_dt.tzinfo):
                print("WARNING: Jira access token appears to be expired (expires_at=%s)" % expires_at)
        except Exception:
            # ignore parse failure
            pass

    # Construct Jira URL using cloud_id
    # Note: atlassian-python-api expects the base URL that the library will use.
    jira_url = f"https://api.atlassian.com/ex/jira/{cloud_id}"

    jira_client = Jira(
        url=jira_url,
        token=access_token,
        cloud=True,
    )

    return jira_client


# Helper to find user account id for assignee lookups
def get_user_account_id(jira_client: Jira, email_or_username: str) -> Optional[str]:
    try:
        users = jira_client.user_find_by_user_string(query=email_or_username)
        if users and len(users) > 0:
            return users[0].get("accountId")
        return None
    except Exception as e:
        print(f"Error finding user: {e}")
        return None


# --- MCP tools ---
@mcp.tool()
def jira_search_issues(jql: str, max_results: int = 50, fields: Optional[str] = None, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)

        if not fields:
            fields = "key,summary,status,assignee,priority,issuetype,created,updated"

        results = jira_client.jql(
            jql=jql,
            limit=min(max_results, 100),
            fields=fields,
        )

        issues = []
        for issue in results.get("issues", []):
            fields_data = issue.get("fields", {})
            issues.append({
                "key": issue.get("key"),
                "summary": fields_data.get("summary"),
                "status": fields_data.get("status", {}).get("name"),
                "assignee": fields_data.get("assignee", {}).get("displayName") if fields_data.get("assignee") else "Unassigned",
                "priority": fields_data.get("priority", {}).get("name") if fields_data.get("priority") else None,
                "issue_type": fields_data.get("issuetype", {}).get("name"),
                "created": fields_data.get("created"),
                "updated": fields_data.get("updated"),
                "url": f"https://jira.atlassian.com/browse/{issue.get('key')}"
            })

        return {
            "success": True,
            "total": results.get("total", 0),
            "returned": len(issues),
            "jql": jql,
            "issues": issues,
        }
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to execute JQL search: {jql}"}


@mcp.tool()
def jira_get_issue(issue_key: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        issue = jira_client.issue(issue_key)
        fields = issue.get("fields", {})

        return {
            "success": True,
            "issue_key": issue.get("key"),
            "summary": fields.get("summary"),
            "description": fields.get("description"),
            "status": fields.get("status", {}).get("name"),
            "issue_type": fields.get("issuetype", {}).get("name"),
            "priority": fields.get("priority", {}).get("name") if fields.get("priority") else None,
            "assignee": fields.get("assignee", {}).get("displayName") if fields.get("assignee") else "Unassigned",
            "reporter": fields.get("reporter", {}).get("displayName"),
            "created": fields.get("created"),
            "updated": fields.get("updated"),
            "labels": fields.get("labels", []),
            "components": [c.get("name") for c in fields.get("components", [])],
            "project": fields.get("project", {}).get("name"),
            "url": f"https://jira.atlassian.com/browse/{issue.get('key')}"
        }
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to retrieve issue {issue_key}"}


@mcp.tool()
def jira_add_comment(issue_key: str, comment: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        result = jira_client.issue_add_comment(issue_key, comment)
        return {"success": True, "issue_key": issue_key, "comment_id": result.get('id') if result else None, "message": f"Successfully added comment to {issue_key}"}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to add comment to {issue_key}"}


@mcp.tool()
def jira_transition_issue(issue_key: str, status: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        status = str(status).strip()

        transition_id = jira_client.get_transition_id_to_status_name(issue_key, status)
        if not transition_id:
            return {"success": False, "error": f"No transition found to status '{status}'", "message": f"Available transitions might not include '{status}'"}

        jira_client.set_issue_status_by_transition_id(issue_key, transition_id)

        return {"success": True, "issue_key": issue_key, "new_status": status, "message": f"Successfully transitioned {issue_key} to '{status}'"}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to transition issue {issue_key}"}


@mcp.tool()
def jira_get_transitions(issue_key: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        issue = jira_client.issue(issue_key)
        current_status = issue.get('fields', {}).get('status', {}).get('name')
        transitions_response = jira_client.get_issue_transitions(issue_key)

        if isinstance(transitions_response, list):
            transitions_list = transitions_response
        else:
            transitions_list = []

        transitions = []
        for trans in transitions_list:
            transitions.append({
                "id": trans.get('id'),
                "name": trans.get('name'),
                "to_status": trans['to']['name'] if isinstance(trans.get('to'), dict) else trans.get('to')
            })

        return {"success": True, "issue_key": issue_key, "current_status": current_status, "transitions": transitions}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to get transitions for {issue_key}"}


@mcp.tool()
def jira_create_issue(project_key: str, summary: str, issue_type: str, 
                     description: Optional[str] = None, priority: Optional[str] = None,
                     assignee: Optional[str] = None, labels: Optional[List[str]] = None,
                     components: Optional[List[str]] = None, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)

        fields = {
            "project": {"key": project_key},
            "summary": summary,
            "issuetype": {"name": issue_type}
        }

        if description:
            fields["description"] = description
        if priority:
            fields["priority"] = {"name": priority}
        if assignee:
            account_id = get_user_account_id(jira_client, assignee)
            if account_id:
                fields["assignee"] = {"accountId": account_id}
        if labels:
            fields["labels"] = labels
        if components:
            fields["components"] = [{"name": comp} for comp in components]

        new_issue = jira_client.issue_create(fields=fields)
        issue_key = new_issue.get('key')

        return {"success": True, "issue_key": issue_key, "url": f"https://jira.atlassian.com/browse/{issue_key}", "message": f"Successfully created issue {issue_key}"}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to create issue in project {project_key}"}


@mcp.tool()
def jira_get_project(project_key: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        project = jira_client.project(project_key)

        issue_types = [
            {"id": it.get('id'), "name": it.get('name'), "description": it.get('description')}
            for it in project.get('issueTypes', [])
        ]

        components = [
            {"id": comp.get('id'), "name": comp.get('name'), "description": comp.get('description')}
            for comp in project.get('components', [])
        ]

        return {"success": True, "key": project.get('key'), "name": project.get('name'), "description": project.get('description'), "lead": project.get('lead', {}).get('displayName') if project.get('lead') else None, "project_type": project.get('projectTypeKey'), "url": f"https://jira.atlassian.com/browse/{project.get('key')}", "issue_types": issue_types, "components": components}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to retrieve project {project_key}"}


@mcp.tool()
def jira_update_issue(
    issue_key: str,
    summary: Optional[str] = None,
    description: Optional[str] = None,
    priority: Optional[str] = None,
    assignee: Optional[str] = None,
    labels: Optional[List[str]] = None,
    components: Optional[List[str]] = None,
    tokens_path: Optional[str] = None
) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)

        fields = {}
        updated_fields = []

        if summary is not None:
            fields["summary"] = summary
            updated_fields.append("summary")
        if description is not None:
            fields["description"] = description
            updated_fields.append("description")
        if priority is not None:
            fields["priority"] = {"name": priority}
            updated_fields.append("priority")

        if assignee is not None:
            if assignee.lower() in ['unassigned', 'null', 'none', '']:
                fields["assignee"] = None
                updated_fields.append("assignee (unassigned)")
            else:
                if assignee.startswith('712020:') or (len(assignee) > 20 and '-' in assignee):
                    account_id = assignee
                else:
                    account_id = get_user_account_id(jira_client, assignee)

                if account_id:
                    fields["assignee"] = {"accountId": account_id}
                    updated_fields.append(f"assignee ({assignee})")
                else:
                    return {"success": False, "error": f"User '{assignee}' not found", "message": "Please provide a valid email, username, or account ID"}

        if labels is not None:
            fields["labels"] = labels
            updated_fields.append("labels")

        if components is not None:
            fields["components"] = [{"name": comp} for comp in components]
            updated_fields.append("components")

        if not fields:
            return {"success": False, "error": "No fields provided to update", "message": "Provide at least one field to update (summary, description, priority, assignee, labels, or components)"}

        jira_client.update_issue_field(issue_key, fields)

        return {"success": True, "issue_key": issue_key, "updated_fields": updated_fields, "message": f"Successfully updated {issue_key}: {', '.join(updated_fields)}", "url": f"https://jira.atlassian.com/browse/{issue_key}"}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to update issue {issue_key}"}


@mcp.tool()
def jira_assign_issue(issue_key: str, assignee: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)

        if assignee.lower() in ['unassigned', 'null', 'none']:
            jira_client.update_issue_field(issue_key, {"assignee": None})
            return {"success": True, "issue_key": issue_key, "assignee": "Unassigned", "message": f"Successfully unassigned {issue_key}"}
        else:
            account_id = get_user_account_id(jira_client, assignee)
            if account_id:
                jira_client.update_issue_field(issue_key, {"assignee": {"accountId": account_id}})
                return {"success": True, "issue_key": issue_key, "assignee": assignee, "message": f"Successfully assigned {issue_key} to {assignee}"}
            else:
                return {"success": False, "error": f"User '{assignee}' not found", "message": "Please provide a valid email or username"}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to assign issue {issue_key}"}


@mcp.tool()
def jira_get_all_users(max_results: int = 50, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        users_response = jira_client.user_find_by_user_string(query='.', start=0, limit=min(max_results, 1000), include_inactive_users=True)

        users = []
        for user in users_response:
            if user.get('accountType') == 'atlassian':
                users.append({"account_id": user.get('accountId'), "display_name": user.get('displayName'), "email": user.get('emailAddress'), "active": user.get('active', True)})

        return {"success": True, "total": len(users), "users": users}
    except Exception as e:
        return {"success": False, "error": str(e), "message": "Failed to retrieve users from workspace"}


@mcp.tool()
def jira_get_issue_watchers(issue_key: str, tokens_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        jira_client = get_jira_client_from_tokens(tokens_path)
        watchers_response = jira_client.issue_get_watchers(issue_key)

        watchers = []
        for watcher in watchers_response.get('watchers', []):
            watchers.append({"account_id": watcher.get('accountId'), "display_name": watcher.get('displayName'), "email": watcher.get('emailAddress'), "active": watcher.get('active', True)})

        return {"success": True, "issue_key": issue_key, "watcher_count": len(watchers), "watchers": watchers}
    except Exception as e:
        return {"success": False, "error": str(e), "message": f"Failed to get watchers for issue {issue_key}"}


if __name__ == "__main__":
   
    mcp.run(transport="sse", host="0.0.0.0", port=3000)
