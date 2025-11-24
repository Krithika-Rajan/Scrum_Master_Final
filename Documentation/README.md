# 📘 OAuth + Slack MCP + Jira MCP + LangGraph Agent — Full Setup Guide

## 📂 Project Structure
```
backend/
  main.py         # FastAPI OAuth backend (Slack + Jira). Saves tokens.json
  slack.py        # Slack MCP server (SSE)
  jira.py         # Jira MCP server (reads tokens.json)
  langraph.py     # LangGraph agent using Slack + Jira MCP tools
  .env            # your real environment variables
  tokens.json     # generated after OAuth flows
frontend/
  (React OAuth UI)
```

---

# 🚀 1. Install Backend Requirements


pip install -r requirements.txt
```

---

# 🔧 2. Create Your `.env`

Copy the sample below into `backend/.env` and fill with your real credentials:

```
TEAM_API_KEY=your_team_key
TOKENS_FILE=./tokens.json

# Slack OAuth
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=
SLACK_REDIRECT_URI=http://localhost:8000/oauth/slack/callback

# Jira OAuth
JIRA_CLIENT_ID=
JIRA_CLIENT_SECRET=
JIRA_REDIRECT_URI=http://localhost:8000/oauth/jira/callback

# LangGraph / Google
GOOGLE_API_KEY=

# UI origin
FRONTEND_ORIGIN=http://localhost:5173
```

---

# 🖥️ 3. Start FastAPI OAuth Backend

```
cd backend
uvicorn main:app --reload --port 8000
```

This exposes:

- /oauth/slack/authorize  
- /oauth/slack/callback  
- /oauth/jira/authorize  
- /oauth/jira/callback  
- writes tokens to tokens.json

Run this **before** doing OAuth from frontend.

---

# 🌐 4. Start Frontend (React)

```
cd frontend
npm install
npm run dev
```

Open the URL printed (usually http://localhost:5173).

Click:

- **Connect Slack**
- **Connect Jira**

This generates `tokens.json`.

You must complete this before running the MCP servers or agent.

---

# 🗂️ 5. Verify `tokens.json`

After OAuth finishes, check:

```
backend/tokens.json
```

Should contain Slack + Jira token objects.

If empty/missing → redo OAuth.

---

# 🛰️ 6. Start Slack MCP Server (SSE)

```
cd backend
python slack.py
```

---

# 🛰️ 7. Start Jira MCP Server

```
cd backend
python jira.py
```

---

# 🤖 8. Start LangGraph Agent

```
cd backend
python langraph.py
```

The agent loads:

- Slack MCP tools  
- Jira MCP tools  

Then waits for your prompt.

### OAuth popup closes instantly?
- redirect URI mismatch in Slack/Jira app settings


