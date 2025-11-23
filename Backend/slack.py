# slack.py
"""
Slack MCP server (full toolset) with robust token loading and file-upload support.

Features:
- Loads Slack token from tokens.json (access_token / bot_token / user_token / raw.authed_user / raw.access_token)
- Header override support via MCP request_context (x-slack-access-token / x-slack-bot-token / x-slack-user-token)
- Optional token service fallback (if TOKEN_SERVICE_URL configured)
- Full Slack toolset (send, list channels/users, history, reactions, threads, channel management, etc.)
- File upload tool supports:
    A) `file_path` str pointing to an existing local file
    B) `file_bytes` (base64-encoded string OR raw bytes) sent via MCP; saved to a temp file and uploaded
    C) If neither provided, uses the uploaded-file path from conversation history (developer-provided)
       — THIS path is included as UPLOADED_FILE_LOCAL_PATH (will be transformed upstream to an URL).
- Run: python slack.py
- Point MultiServerMCPClient to: http://localhost:8001/sse (transport="sse")
"""

import os
import json
import tempfile
import base64
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from fastmcp import FastMCP, Context

load_dotenv()

# -------------------------------------------------------------------------
# Developer-provided uploaded file local path (used only as fallback if no file bytes/path provided)
# The developer requested using the uploaded file in conversation history.
UPLOADED_FILE_LOCAL_PATH = "/mnt/data/90606f03-c744-4a02-8b59-609a67c2d2dc.png"
# -------------------------------------------------------------------------

# Optional token service (kept for compatibility)
TOKEN_SERVICE_URL = os.getenv("TOKEN_SERVICE_URL", None)
TOKEN_SERVICE_API_KEY = os.getenv("TOKEN_SERVICE_API_KEY", None)

# ---------------------------
# Token loading utilities
# ---------------------------
def load_tokens_json_entries() -> List[Dict[str, Any]]:
    try:
        path = os.path.join(os.getcwd(), "tokens.json")
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return [data]
    except Exception as e:
        print("Warning: could not read tokens.json:", e)
    return []

def find_slack_entry() -> Optional[Dict[str, Any]]:
    entries = load_tokens_json_entries()
    for e in entries:
        if e.get("provider") == "slack":
            return e
    return None

def extract_token_from_entry(entry: Dict[str, Any]) -> Optional[str]:
    if not entry:
        return None
    for k in ("access_token", "bot_token", "user_token"):
        t = entry.get(k)
        if t:
            return t
    raw = entry.get("raw") if isinstance(entry.get("raw"), dict) else {}
    authed = raw.get("authed_user") if isinstance(raw.get("authed_user"), dict) else {}
    token = authed.get("access_token") or raw.get("access_token")
    if token:
        return token
    return None

def load_slack_token() -> str:
    entry = find_slack_entry()
    if entry:
        token = extract_token_from_entry(entry)
        if token:
            # best-effort field detection for logging
            used_field = None
            for k in ("access_token", "bot_token", "user_token"):
                if entry.get(k):
                    used_field = k
                    break
            if not used_field:
                used_field = "raw"
            print(f"Using Slack token from tokens.json ({used_field})")
            return token

    env = os.getenv("SLACK_ACCESS_TOKEN")
    if env:
        print("Using Slack token from environment SLACK_ACCESS_TOKEN")
        return env

    # token service fallback (if configured)
    if TOKEN_SERVICE_URL:
        try:
            import httpx
            url = f"{TOKEN_SERVICE_URL.rstrip('/')}/get-token"
            headers = {}
            if TOKEN_SERVICE_API_KEY:
                headers["x-api-key"] = TOKEN_SERVICE_API_KEY
            r = httpx.get(url, params={"provider": "slack"}, headers=headers, timeout=10.0)
            r.raise_for_status()
            data = r.json()
            entry = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)
            if entry:
                token = extract_token_from_entry(entry)
                if token:
                    print("Using Slack token from TOKEN_SERVICE_URL response")
                    return token
        except Exception as e:
            print("Warning: token service lookup failed:", e)

    raise ValueError("Slack access token not found in tokens.json, environment (SLACK_ACCESS_TOKEN), or token service.")


# ---------------------------
# Build WebClient from context (header override + other fallbacks)
# ---------------------------
def get_slack_client_from_context(ctx: Optional[Context] = None, user_id: Optional[str] = None, prefer_user_token: bool = False) -> WebClient:
    # 1) Header override
    if ctx and getattr(ctx, "request_context", None):
        rc = ctx.request_context
        headers = getattr(rc, "headers", {}) or {}
        header_token = (
            headers.get("x-slack-access-token")
            or headers.get("X-Slack-Access-Token")
            or headers.get("x-slack-bot-token")
            or headers.get("X-Slack-Bot-Token")
            or headers.get("x-slack-user-token")
            or headers.get("X-Slack-User-Token")
        )
        if header_token:
            print("Using Slack token from MCP header override")
            return WebClient(token=header_token)

    # 2) token service (optional)
    if TOKEN_SERVICE_URL:
        try:
            import httpx
            url = f"{TOKEN_SERVICE_URL.rstrip('/')}/get-token"
            headers = {}
            if TOKEN_SERVICE_API_KEY:
                headers["x-api-key"] = TOKEN_SERVICE_API_KEY
            params = {"provider": "slack"}
            if user_id:
                params["user_id"] = user_id
            r = httpx.get(url, params=params, headers=headers, timeout=10.0)
            r.raise_for_status()
            data = r.json()
            entry = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)
            if entry:
                token = extract_token_from_entry(entry)
                if token:
                    print("Using Slack token from token service")
                    return WebClient(token=token)
        except Exception as e:
            print("Warning: token service fetch failed:", e)

    # 3) tokens.json / env fallback
    entry = find_slack_entry()
    if entry:
        if prefer_user_token and entry.get("user_token"):
            print("Using Slack user_token from tokens.json")
            return WebClient(token=entry.get("user_token"))
        token = extract_token_from_entry(entry)
        if token:
            return WebClient(token=token)

    env = os.getenv("SLACK_ACCESS_TOKEN")
    if env:
        return WebClient(token=env)

    raise ValueError("No Slack token found (header override, token service, tokens.json or SLACK_ACCESS_TOKEN).")


# ---------------------------
# Utility: save bytes (base64 or raw) to a temp file
# ---------------------------
def save_bytes_to_tempfile(file_bytes: bytes, suffix: str = "") -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    with open(path, "wb") as f:
        f.write(file_bytes)
    return path

def decode_file_bytes(file_bytes_param) -> bytes:
    """
    Accepts either:
      - raw bytes
      - base64-encoded string
    Returns bytes.
    """
    if file_bytes_param is None:
        return None
    if isinstance(file_bytes_param, (bytes, bytearray)):
        return bytes(file_bytes_param)
    if isinstance(file_bytes_param, str):
        # assume base64 encoded
        try:
            return base64.b64decode(file_bytes_param)
        except Exception:
            # If not valid base64, try UTF-8 encode
            return file_bytes_param.encode("utf-8")
    raise ValueError("Unsupported file_bytes type")


# ---------------------------
# MCP server & tools (full set)
# ---------------------------
mcp = FastMCP("Slack Automation MCP Server")


# ---- Basic messaging ----
@mcp.tool()
def slack_send_message(channel_id: str, text: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.chat_postMessage(channel=channel_id, text=text)
        return {"ok": True, "ts": res.get("ts"), "message": res.data}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_standup(user_name: str, channel_id: str, standup_text: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        message = f"👋 Hi {user_name}, starting your daily standup!\n{standup_text}"
        res = client.chat_postMessage(channel=channel_id, text=message)
        return {"ok": True, "ts": res.get("ts"), "message": message}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---- Listing ----
@mcp.tool()
def slack_list_channels(ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.conversations_list(limit=1000)
        channels = [{"id": c.get("id"), "name": c.get("name"), "is_private": c.get("is_private", False)} for c in res.get("channels", [])]
        return {"ok": True, "channels": channels}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_list_users(ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.users_list()
        users = [{"id": m.get("id"), "name": m.get("real_name"), "email": m.get("profile", {}).get("email", "")} for m in res.get("members", [])]
        return {"ok": True, "users": users}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---- User lookup & conversations ----
@mcp.tool()
def slack_find_user_by_email(email: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=True)
        res = client.users_lookupByEmail(email=email)
        return {"ok": True, "user": res.get("user")}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_fetch_conversation_history(channel_id: str, limit: int = 10, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=True)
        res = client.conversations_history(channel=channel_id, limit=limit)
        return {"ok": True, "messages": res.get("messages", [])}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---- Reactions / threads / pins ----
@mcp.tool()
def slack_add_reaction(channel_id: str, timestamp: str, emoji: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.reactions_add(channel=channel_id, timestamp=timestamp, name=emoji)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_thread_reply(channel_id: str, thread_ts: str, text: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.chat_postMessage(channel=channel_id, text=text, thread_ts=thread_ts)
        return {"ok": True, "ts": res.get("ts")}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_pin_message(channel_id: str, timestamp: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.pins_add(channel=channel_id, timestamp=timestamp)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_unpin_message(channel_id: str, timestamp: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.pins_remove(channel=channel_id, timestamp=timestamp)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---- Profile / user info / conversations ----
@mcp.tool()
def slack_get_user_profile(ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=True)
        auth = client.auth_test()
        user_slack_id = auth.get("user_id")
        profile = client.users_profile_get(user=user_slack_id).get("profile")
        return {"ok": True, "user_id": user_slack_id, "profile": profile}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


@mcp.tool()
def slack_list_user_conversations(limit: int = 100, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=True)
        res = client.users_conversations(limit=limit)
        convs = res.get("channels", [])
        conversations = [{"id": c.get("id"), "name": c.get("name", "DM")} for c in convs]
        return {"ok": True, "conversations": conversations}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---- File upload (supports file_path, file_bytes, or fallback to uploaded file) ----
@mcp.tool()
def slack_upload_file(channel_id: str, file_path: Optional[str] = None, file_bytes: Optional[bytes] = None, title: Optional[str] = None, initial_comment: Optional[str] = None, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Upload a file to Slack.
    Accepts:
      - file_path: path to an existing file on the MCP server
      - file_bytes: raw bytes or base64-encoded string (will be decoded and saved to a temp file)
      - If neither provided, falls back to UPLOADED_FILE_LOCAL_PATH (developer-provided)
    Returns:
      {"ok": True, "file": <slack file object>, "local_path": "<path used>"} on success
      {"ok": False, "error": ...} on failure
    """
    temp_path = None
    used_path = None
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)

        # 1) If file_bytes provided, decode and save to temp file
        if file_bytes is not None:
            try:
                decoded = decode_file_bytes(file_bytes)
                suffix = ""
                # try deducing suffix from title if provided
                if title and "." in title:
                    suffix = "." + title.split(".")[-1]
                temp_path = save_bytes_to_tempfile(decoded, suffix=suffix)
                used_path = temp_path
            except Exception as e:
                return {"ok": False, "error": f"Failed to decode/save file_bytes: {e}"}

        # 2) Else if file_path provided and exists, use it
        elif file_path:
            if not os.path.exists(file_path):
                return {"ok": False, "error": f"file_path not found: {file_path}"}
            used_path = file_path

        # 3) Else fallback to developer-provided uploaded file path
        else:
            if os.path.exists(UPLOADED_FILE_LOCAL_PATH):
                used_path = UPLOADED_FILE_LOCAL_PATH
            else:
                return {"ok": False, "error": "No file provided, and fallback uploaded file not found."}

        # Upload to Slack
        with open(used_path, "rb") as f:
            res = client.files_upload(channels=channel_id, file=f, title=title, initial_comment=initial_comment)
        return {"ok": True, "file": res.get("file"), "local_path": used_path}

    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        # cleanup temp file if used
        try:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass


# ---- Channel management / invites / kicks / archive / rename / topic / purpose / schedule / open dm ----
@mcp.tool()
def slack_invite_user(channel_id: str, user_id: str, ctx: Context = None, user_id_ctx: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id_ctx, prefer_user_token=False)
        res = client.conversations_invite(channel=channel_id, users=user_id)
        return {"ok": True, "result": res}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_kick_user(channel_id: str, user_id: str, ctx: Context = None, user_id_ctx: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id_ctx, prefer_user_token=False)
        res = client.conversations_kick(channel=channel_id, user=user_id)
        return {"ok": True, "result": res}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_create_channel(name: str, is_private: bool = False, invite_user_id: Optional[str] = None, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.conversations_create(name=name, is_private=is_private)
        channel = res.get("channel", {})
        channel_id = channel.get("id")
        if invite_user_id and channel_id:
            client.conversations_invite(channel=channel_id, users=invite_user_id)
        return {"ok": True, "channel": {"id": channel_id, "name": channel.get("name")}}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_archive_channel(channel_id: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.conversations_archive(channel=channel_id)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_rename_channel(channel_id: str, new_name: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.conversations_rename(channel=channel_id, name=new_name)
        return {"ok": True, "channel": res.get("channel")}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_set_topic(channel_id: str, topic: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.conversations_setTopic(channel=channel_id, topic=topic)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_set_purpose(channel_id: str, purpose: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        client.conversations_setPurpose(channel=channel_id, purpose=purpose)
        return {"ok": True}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_schedule_message(channel_id: str, text: str, post_at: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.chat_scheduleMessage(channel=channel_id, text=text, post_at=post_at)
        return {"ok": True, "scheduled_message_id": res.get("scheduled_message_id")}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}

@mcp.tool()
def slack_open_dm(slack_user_id: str, ctx: Context = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        client = get_slack_client_from_context(ctx, user_id=user_id, prefer_user_token=False)
        res = client.conversations_open(users=slack_user_id)
        return {"ok": True, "channel_id": res.get("channel", {}).get("id")}
    except SlackApiError as e:
        return {"ok": False, "error": getattr(e, "response", None).data if getattr(e, "response", None) else str(e)}


# ---------------------------
# Run MCP Server
# ---------------------------
if __name__ == "__main__":
    host = os.getenv("SLACK_MCP_HOST", "0.0.0.0")
    port = int(os.getenv("SLACK_MCP_PORT", 8001))
    print(f"Starting Slack MCP server on http://{host}:{port}/sse")
    mcp.run(transport="sse", host=host, port=port)
