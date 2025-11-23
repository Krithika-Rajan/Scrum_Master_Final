# main.py
import os
import json
import tempfile
from urllib.parse import urlencode
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, HTMLResponse
from dotenv import load_dotenv
import httpx

load_dotenv()

app = FastAPI()

# Local tokens file
TOKENS_FILE = os.getenv("TOKENS_FILE", "tokens.json")
TEAM_API_KEY = os.getenv("TEAM_API_KEY", "scrummaster123")  # used by /get-token

def _ensure_tokens_file():
    if not os.path.exists(TOKENS_FILE):
        with open(TOKENS_FILE, "w") as f:
            json.dump([], f)

def load_tokens() -> List[Dict[str, Any]]:
    _ensure_tokens_file()
    with open(TOKENS_FILE, "r") as f:
        try:
            data = json.load(f)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

def save_tokens_atomic(tokens: List[Dict[str, Any]]):
    dirn = os.path.dirname(os.path.abspath(TOKENS_FILE)) or "."
    fd, tmp = tempfile.mkstemp(dir=dirn)
    with os.fdopen(fd, "w") as f:
        json.dump(tokens, f, default=str, indent=2)
    os.replace(tmp, TOKENS_FILE)

def upsert_token(entry: Dict[str, Any]):
    """
    Insert or update an entry in tokens.json. Dedup by provider+team_id or provider+user_id.
    """
    tokens = load_tokens()
    provider = entry.get("provider")
    matched = False

    for i, t in enumerate(tokens):
        if t.get("provider") != provider:
            continue
        # prefer team_id or user_id matches
        if entry.get("team_id") and entry.get("team_id") == t.get("team_id"):
            tokens[i] = {**t, **entry}
            matched = True
            break
        if entry.get("user_id") and entry.get("user_id") == t.get("user_id"):
            tokens[i] = {**t, **entry}
            matched = True
            break
    if not matched:
        tokens.append(entry)
    save_tokens_atomic(tokens)

def query_tokens(provider: Optional[str] = None, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    tokens = load_tokens()
    if provider:
        tokens = [t for t in tokens if t.get("provider") == provider]
    if user_id:
        def matches_user(t):
            if t.get("user_id") == user_id:
                return True
            raw = t.get("raw") or {}
            if isinstance(raw, dict):
                au = raw.get("authed_user") or {}
                if isinstance(au, dict) and au.get("id") == user_id:
                    return True
                team = raw.get("team") or {}
                if isinstance(team, dict) and team.get("id") == user_id:
                    return True
            return False
        tokens = [t for t in tokens if matches_user(t)]
    return tokens

# -------------------------
# ENV / OAuth config
# -------------------------
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")

# Slack OAuth V2 endpoints
SLACK_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"
SLACK_CLIENT_ID = os.getenv("SLACK_CLIENT_ID")
SLACK_CLIENT_SECRET = os.getenv("SLACK_CLIENT_SECRET")
SLACK_REDIRECT_URI = os.getenv("SLACK_REDIRECT_URI")

# Jira (kept unchanged if you still use)
JIRA_CLIENT_ID = os.getenv("JIRA_CLIENT_ID")
JIRA_CLIENT_SECRET = os.getenv("JIRA_CLIENT_SECRET")
JIRA_REDIRECT_URI = os.getenv("JIRA_REDIRECT_URI")
JIRA_AUTH_URL = "https://auth.atlassian.com/authorize"
JIRA_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
JIRA_API_URL = "https://api.atlassian.com"

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {"status": "ok"}

# -------------------------
# Slack authorize (OAuth V2)
# -------------------------
@app.get("/oauth/slack/authorize")
def slack_authorize():
    params = {
        "client_id": SLACK_CLIENT_ID,
        "scope": (
            "channels:read,"
            "channels:join,"
            "conversations.connect:read,"
            "conversations.connect:write,"
            "chat:write,"
            "chat:write.public,"
            "reactions:read,"
            "reactions:write"
        ),
        "user_scope": (
            "channels:read,"
            "channels:history,"
            "channels:write,"
            "groups:read,"
            "groups:history,"
            "groups:write,"
            "im:read,"
            "im:history,"
            "im:write,"
            "mpim:read,"
            "mpim:history,"
            "mpim:write,"
            "users:read,"
            "users:read.email,"
            "users.profile:read,"
            "chat:write"
        ),
        "redirect_uri": SLACK_REDIRECT_URI,
        "response_type": "code",
    }
    url = f"{SLACK_AUTH_URL}?{urlencode(params)}"
    return RedirectResponse(url)

# -------------------------
# Slack callback -> exchange code and store both tokens
# -------------------------
@app.get("/oauth/slack/callback")
async def slack_callback(code: str, state: Optional[str] = None):
    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            SLACK_TOKEN_URL,
            data={
                "client_id": SLACK_CLIENT_ID,
                "client_secret": SLACK_CLIENT_SECRET,
                "code": code,
                "redirect_uri": SLACK_REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        token_data = token_res.json()

    # Bot token (xoxb-...)
    bot_token = token_data.get("access_token")
    # authed_user may contain user access token (xoxp-...) if user_scope requested
    authed_user = token_data.get("authed_user") or {}
    user_token = authed_user.get("access_token")

    team_id = None
    if isinstance(token_data.get("team"), dict):
        team_id = token_data["team"].get("id")
    user_id = None
    if isinstance(authed_user, dict):
        user_id = authed_user.get("id")

    entry = {
        "provider": "slack",
        "bot_token": bot_token,
        "user_token": user_token,
        "raw": token_data,
        "team_id": team_id,
        "user_id": user_id,
        "scope": token_data.get("scope"),
        "created_at": datetime.utcnow().isoformat()
    }

    upsert_token(entry)

    # send tokens (presence) back to frontend via postMessage
    # Note: do NOT expose real tokens to third-party origins in production
    token_json = json.dumps(token_data)

    return HTMLResponse(f"""
    <script>
      window.opener.postMessage({{
        provider: "slack",
        token_data: {token_json}
      }}, "*");
      window.close();
    </script>
    """)


# -------------------------
# Jira authorize / callback (unchanged behavior) - keep if needed
# -------------------------
@app.get("/oauth/jira/authorize")
def jira_authorize():
    params = {
        "audience": "api.atlassian.com",
        "client_id": JIRA_CLIENT_ID,
        "scope": "read:jira-work write:jira-work manage:jira-project offline_access",
        "redirect_uri": JIRA_REDIRECT_URI,
        "response_type": "code",
        "prompt": "consent"
    }
    url = f"{JIRA_AUTH_URL}?{urlencode(params)}"
    return RedirectResponse(url)

@app.get("/oauth/jira/callback")
async def jira_callback(code: str):
    async with httpx.AsyncClient() as client:
        token_res = await client.post(
            JIRA_TOKEN_URL,
            json={
                "grant_type": "authorization_code",
                "client_id": JIRA_CLIENT_ID,
                "client_secret": JIRA_CLIENT_SECRET,
                "code": code,
                "redirect_uri": JIRA_REDIRECT_URI,
            },
        )
        token_data = token_res.json()

        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in")

        cloud_id = None
        try:
            cloud_res = await client.get(
                f"{JIRA_API_URL}/oauth/token/accessible-resources",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resources = cloud_res.json()
            if isinstance(resources, list) and len(resources) > 0:
                cloud_id = resources[0].get("id")
        except Exception:
            cloud_id = None

    expires_at = (datetime.utcnow() + timedelta(seconds=expires_in)).isoformat() if expires_in else None

    entry = {
        "provider": "jira",
        "access_token": access_token,
        "refresh_token": refresh_token,
        "raw": token_data,
        "cloud_id": cloud_id,
        "expires_at": expires_at,
        "created_at": datetime.utcnow().isoformat()
    }
    upsert_token(entry)

    return HTMLResponse(f"""
        <script>
            window.opener.postMessage({{
                provider: "jira",
                access_token: "{access_token}",
                cloud_id: "{cloud_id}"
            }}, "*");
            window.close();
        </script>
    """)

# -------------------------
# GET TOKENS (for teammates / services)
# -------------------------
@app.get("/get-token")
def get_token(
    x_api_key: Optional[str] = Header(None),
    provider: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
):
    # Require team API key
    if not x_api_key or x_api_key != TEAM_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")

    tokens = query_tokens(provider=provider, user_id=user_id)
    return tokens
