import { useState, useEffect } from "react";

function App() {
  const [jiraToken, setJiraToken] = useState(null);
  const [jiraCloudId, setJiraCloudId] = useState(null);
  const [jiraShowFull, setJiraShowFull] = useState(false);

  const [slackToken, setSlackToken] = useState(null);
  const [message, setMessage] = useState(null);

  const BACKEND_URL = "http://localhost:8000"; // update if needed (or your ngrok URL)

  // Helper: get origin for postMessage checking (allow only from backend)
  const allowedOrigin = (() => {
    try {
      const u = new URL(BACKEND_URL);
      return u.origin;
    } catch {
      return BACKEND_URL;
    }
  })();

  useEffect(() => {
    function handleMessage(event) {
      // DEV: check origin - in production change this to exact origin(s) you trust
      if (event.origin !== allowedOrigin && !event.origin.includes("ngrok")) {
        // ignore messages from unknown origins (but allow ngrok dev URLs if you're using one)
        return;
      }
      const data = event.data || {};
      if (data.provider === "jira") {
        setJiraToken(data.access_token || null);
        setJiraCloudId(data.cloud_id || null);
        setMessage("Jira connected");
      } else if (data.provider === "slack") {
        // Slack may send token_data object; prefer access_token or id_token
        const tok =
          (data.token_data && (data.token_data.access_token || data.token_data.id_token)) ||
          (typeof data.token_data === "string" ? data.token_data : null);
        setSlackToken(tok);
        setMessage("Slack connected");
      }
    }

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [allowedOrigin]);

  function openPopup(url) {
    const width = 600;
    const height = 700;
    const left = window.screenX + (window.innerWidth - width) / 2;
    const top = window.screenY + (window.innerHeight - height) / 2;
    const features = `toolbar=no,location=no,status=no,menubar=no,scrollbars=yes,resizable=yes,width=${width},height=${height},top=${top},left=${left}`;
    const popup = window.open(url, "oauth_popup", features);
    if (!popup) {
      setMessage("Popup blocked — allow popups for this site.");
    } else {
      popup.focus();
    }
  }

  const connectJira = () => openPopup(`${BACKEND_URL}/oauth/jira/authorize`);
  const connectSlack = () => openPopup(`${BACKEND_URL}/oauth/slack/authorize`);

  // copy helper
  const copyToClipboard = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      setMessage("Copied to clipboard");
      setTimeout(() => setMessage(null), 2000);
    } catch {
      setMessage("Copy failed. Select and copy manually.");
    }
  };

  return (
    <div style={{ padding: "36px", fontFamily: "Inter, Arial, sans-serif" }}>
      <h1 style={{ fontSize: 36 }}>OAuth POC Dashboard</h1>

      <div style={{ display: "flex", gap: 28, marginTop: 28, flexWrap: "wrap" }}>
        {/* Jira card */}
        <div style={{ border: "1px solid #e6e6e6", padding: 20, width: 360, borderRadius: 8 }}>
          <h2>Jira</h2>
          <div style={{ display: "flex", gap: 8 }}>
            <button onClick={connectJira}>Connect Jira</button>
            {jiraToken && (
              <>
                <button onClick={() => setJiraShowFull(v => !v)}>
                  {jiraShowFull ? "Hide token" : "Show full token"}
                </button>
                <button onClick={() => copyToClipboard(jiraToken)}>Copy token</button>
              </>
            )}
          </div>

          {jiraToken ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: 14 }}>
                <strong>Access Token:</strong>
              </div>

              {/* token preview or full */}
              <div style={{ marginTop: 6 }}>
                {!jiraShowFull ? (
                  <div style={{ fontFamily: "monospace", background: "#fafafa", padding: 8, borderRadius: 6 }}>
                    {jiraToken.slice(0, 20)}... (hidden) — click "Show full token" to reveal
                  </div>
                ) : (
                  <pre
                    style={{
                      background: "#f7f7f7",
                      padding: 10,
                      borderRadius: 6,
                      overflowX: "auto",
                      maxHeight: 180,
                      whiteSpace: "break-spaces",
                    }}
                  >
                    {jiraToken}
                  </pre>
                )}
              </div>

              <div style={{ marginTop: 10 }}>
                <strong>Cloud ID:</strong>
                <div style={{ fontFamily: "monospace", marginTop: 6 }}>{jiraCloudId || "—"}</div>
              </div>
            </div>
          ) : (
            <div style={{ marginTop: 12, color: "#666" }}>No Jira token — click Connect Jira</div>
          )}
        </div>

        {/* Slack card */}
        <div style={{ border: "1px solid #e6e6e6", padding: 20, width: 360, borderRadius: 8 }}>
          <h2>Slack</h2>
          <div style={{ display: "flex", gap: 8 }}>
            <button onClick={connectSlack}>Connect Slack</button>
            {slackToken && <button onClick={() => copyToClipboard(slackToken)}>Copy token</button>}
          </div>

          {slackToken ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: 14, marginBottom: 8 }}>
                <strong>Access / Token Data:</strong>
              </div>
              <pre
                style={{
                  background: "#f7f7f7",
                  padding: 10,
                  borderRadius: 6,
                  maxHeight: 220,
                  overflow: "auto",
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-all",
                }}
              >
                {slackToken}
              </pre>
            </div>
          ) : (
            <div style={{ marginTop: 12, color: "#666" }}>No Slack token — click Connect Slack</div>
          )}
        </div>
      </div>

      {message && (
        <div style={{ marginTop: 18, color: "#333", background: "#fff8dc", padding: 8, borderRadius: 6 }}>{message}</div>
      )}

      <div style={{ marginTop: 20, color: "#666", fontSize: 13 }}>
        <strong>Dev note:</strong> full tokens are shown only for local testing. Remove token display and clipboard copy in production.
      </div>
    </div>
  );
}

export default App;
