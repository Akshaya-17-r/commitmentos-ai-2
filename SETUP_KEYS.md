# Connect CommitmentOS to the real services

Every key, token and secret goes in **one file: `backend/.env`** on your laptop.

- Never paste a key into a chat (including with Claude), a screenshot, the code, a GitHub issue or the frontend.
- `backend/.env` is listed in `.gitignore`, so it never goes to GitHub. Don't rename it.
- After you change `backend/.env`, stop the app (close both windows) and run `start.bat` again.
- Then run `check.bat`. It tests every connection and writes `backend/connection-report.json` (no secrets in it). Send the report, or its `[FAIL]` lines, if something doesn't work.

Do them in this order. Only steps 0–2 are needed to use the app; the rest are optional.

| # | Service | What it gives you | Cost |
|---|---|---|---|
| 0 | Setup | `.env` with generated secrets | free |
| 1 | MongoDB | the database | free |
| 2 | AI: Gemini or Ollama | reads mail, chat and notes; summaries | free tier / free |
| 3 | Google | Gmail to tasks, Google Calendar, save reports to Drive | free |
| 4 | Jira | two-way issue sync | free up to 10 users |
| 5 | Slack | messages, `/commitment`, approve buttons, channel tasks | free workspace |
| 6 | Microsoft Teams messages | cards to people and channels | needs a work or school Microsoft 365 account |
| 7 | Microsoft sign-in | Teams chats, Outlook mail and calendar to tasks | same |
| 8 | n8n | your own automations | free (runs on your laptop) |
| 9 | Zoom | Zoom links on meetings | free Zoom account works |
| 10 | Notion | reports and project status pages | free |
| 11 | Security | two-step sign-in for HR | — |

---

## 0. First setup (once)

1. Install **Python 3.11 or newer** (python.org, tick "Add to PATH") and **Node.js 22 LTS** (nodejs.org).
2. In the project folder run `setup.bat` (Mac/Linux: `./setup.sh`).
   It creates `backend\.env` and fills `JWT_SECRET`, `TOKEN_ENCRYPTION_KEY`, `N8N_SECRET` and `N8N_INTAKE_KEY` with random values. Don't change those four. If you ever change `TOKEN_ENCRYPTION_KEY`, everyone has to connect Gmail, Microsoft and the rest again.
3. Open `backend\.env` in Notepad or VS Code. Every step below says which lines to fill in.

## 1. MongoDB (required)

**Option A: on your laptop (easiest)**
1. Download **MongoDB Community Server** (MSI) from mongodb.com/try/download/community.
2. Install with "Run service as Network Service user" ticked, so it starts with Windows.
3. Keep the default in `.env`:
   ```
   MONGODB_URI=mongodb://localhost:27017
   MONGODB_DB=commitmentos
   ```

**Option B: MongoDB Atlas (free cloud, so your team can share one database)**
1. cloud.mongodb.com → create a free **M0** cluster.
2. **Database Access** → add a user with a password.
3. **Network Access** → add your current IP address.
4. **Connect → Drivers** → copy the connection string, then put your user's password in it:
   ```
   MONGODB_URI=mongodb+srv://USER:PASSWORD@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
   ```

Check: `check.bat` shows `[OK] MongoDB`.

## 2. AI (required for reading mail, chats and notes)

**Option A: Gemini (Google, free tier)**
1. Go to aistudio.google.com/apikey → **Create API key**.
2. In `.env`:
   ```
   AI_PROVIDER=gemini
   GEMINI_API_KEY=<the key>
   GEMINI_MODEL=gemini-flash-latest
   ```
The key you pasted in our chat earlier must not be used. Delete it on that page and make a new one.

**Option B: Ollama (runs on your laptop, nothing leaves it)**
1. Install from ollama.com.
2. In a terminal: `ollama pull qwen3:8b` (about 5 GB; needs 8 GB or more of RAM).
3. In `.env`:
   ```
   AI_PROVIDER=ollama
   OLLAMA_URL=http://localhost:11434
   OLLAMA_MODEL=qwen3:8b
   ```
4. Optional: also set `GEMINI_API_KEY` and keep `AI_FALLBACK_TO_GEMINI=true`, so Gemini is used whenever Ollama isn't running.

## 3. Google: Gmail, Calendar and Drive

1. console.cloud.google.com → create a project named "CommitmentOS".
2. **APIs & Services → Library**: enable **Gmail API**, **Google Calendar API** and **Google Drive API**.
3. **Google Auth Platform → Branding**: app name "CommitmentOS", your email as support and developer contact.
4. **Audience**: user type **External**. Leave it in **Testing**.
   - **Test users**: add the Gmail address of everyone who will connect (you, Akshaya, Agnus…).
5. **Clients → Create client → Web application**.
   - **Authorised redirect URIs**: `http://localhost:5173/api/gmail/callback`
   - **Create**, then copy the Client ID and Client secret.
6. In `.env`:
   ```
   GOOGLE_CLIENT_ID=<...apps.googleusercontent.com>
   GOOGLE_CLIENT_SECRET=<GOCSPX-...>
   GOOGLE_REDIRECT_URI=http://localhost:5173/api/gmail/callback
   GOOGLE_DRIVE_ENABLED=true
   ```
7. Restart, sign in to CommitmentOS, then **Email → Connect Gmail**. Each person connects their own Gmail.

Notes:
- While the app is in Testing, Google signs people out after 7 days; press Connect Gmail again. That's fine for a project demo.
- Google shows an "unverified app" screen. Click **Continue**: it's your own app.
- Connect from the laptop (`localhost`), not from a phone.

## 4. Jira Cloud

1. If you don't have a site, create a free one at atlassian.com/software/jira/free (e.g. `commitmentos.atlassian.net`).
2. id.atlassian.com/manage-profile/security/api-tokens → **Create API token** (pick the longest expiry).
3. In `.env`:
   ```
   JIRA_BASE_URL=https://<yoursite>.atlassian.net
   JIRA_EMAIL=<the email you sign in to Atlassian with>
   JIRA_API_TOKEN=<the token>
   ```
4. Each person's CommitmentOS email should match their Atlassian email, so issues reach the right person.
   - Issues with no assignee and a label like `owner-divya-nair` go to "Divya Nair".

## 5. Slack

1. api.slack.com/apps → **Create New App → From a manifest** → pick your workspace.
2. Paste the contents of `slack/manifest.json` from this project → **Create**.
3. **Install App → Install to Workspace → Allow**. Copy the **Bot User OAuth Token** (`xoxb-…`).
4. **Basic Information → App-Level Tokens → Generate**: name it "socket", add the scope `connections:write`, then copy the token (`xapp-…`).
5. Channel IDs: in Slack, open the channel → its name at the top → the ID at the bottom (`C0…`).
   - In each of those channels, type `/invite @CommitmentOS`.
6. In `.env`:
   ```
   SLACK_BOT_TOKEN=xoxb-...
   SLACK_APP_TOKEN=xapp-...
   SLACK_DIGEST_CHANNEL=<C0... channel for the morning digest>
   SLACK_READ_CHANNELS=<C0...,C0... channels whose messages become tasks>
   ```
7. People are matched by email: their Slack email must be the same as in CommitmentOS.

No public URL is needed: Socket Mode connects out from your laptop.

## 6. Microsoft Teams messages

You need a work or school Microsoft 365 account; a personal Outlook.com account doesn't have Teams Workflows.

1. In Teams → **Workflows** app (Apps → Workflows) → **Create** → template **"Post to a channel when a webhook request is received"**.
2. Pick the team and channel → **Create**, then copy the URL it shows.
3. In `.env`:
   ```
   TEAMS_WORKFLOW_URL=<the URL>
   ```

If your college tenant blocks Workflows, skip this; everything else works.

## 7. Microsoft sign-in: Teams chats, Outlook mail and calendar

1. entra.microsoft.com → **App registrations → New registration**.
   - Name: CommitmentOS.
   - **Supported account types:** "Accounts in any organizational directory (Multitenant)".
   - **Redirect URI:** platform **Web**, `http://localhost:5173/api/teams/callback`.
   - **Register.**
2. Copy the **Application (client) ID**.
3. **Certificates & secrets → New client secret** (24 months). Copy the secret's **Value** right away; it's shown only once.
4. **API permissions → Add → Microsoft Graph → Delegated**: `User.Read`, `offline_access`, `Chat.Read`, `Mail.Read`, `Calendars.Read`.
5. In `.env`:
   ```
   MS_CLIENT_ID=<application (client) ID>
   MS_CLIENT_SECRET=<secret value>
   MS_TENANT=organizations
   MS_REDIRECT_URI=http://localhost:5173/api/teams/callback
   MS_FEATURES=chat,mail,calendar
   ```
6. Each person: **My profile → Microsoft 365 → Connect**.

If your college blocks "user consent", the sign-in says it needs admin approval. Ask the college IT admin, or use `MS_FEATURES=mail,calendar` with your own Microsoft 365 developer tenant.

## 8. n8n (your own automations)

1. In a terminal, start n8n. It must be allowed to check signatures, and it opens at http://localhost:5678.
   - Windows:
     ```
     set NODE_FUNCTION_ALLOW_BUILTIN=crypto
     npx n8n
     ```
   - Mac/Linux:
     ```
     NODE_FUNCTION_ALLOW_BUILTIN=crypto npx n8n
     ```
2. **Import** `n8n/commitmentos-events.json`.
3. In the **Verify signature** node, replace `paste-your-N8N_SECRET-here` with the `N8N_SECRET` value from your `.env`.
4. In **Create task in CommitmentOS** → Credential → **Header Auth**:
   - Name: `X-CommitmentOS-Key`
   - Value: your `N8N_INTAKE_KEY`
5. Open the **CommitmentOS event** node, copy the **Production URL**, and switch the workflow to **Active**.
6. In `.env`:
   ```
   N8N_WEBHOOK_URL=http://localhost:5678/webhook/commitmentos
   ```
   Leave `N8N_SECRET` and `N8N_INTAKE_KEY` as setup made them.

## 9. Zoom

1. marketplace.zoom.us → **Develop → Build App → Server-to-Server OAuth App**.
2. Copy the **Account ID**, **Client ID** and **Client Secret**.
3. **Scopes**: add `meeting:write:meeting:admin`, `meeting:delete:meeting:admin` and `user:read:user:admin`.
4. Fill in the Information page, then **Activate**.
5. In `.env`:
   ```
   ZOOM_ACCOUNT_ID=...
   ZOOM_CLIENT_ID=...
   ZOOM_CLIENT_SECRET=...
   ZOOM_HOST=<the email you sign in to Zoom with>
   ```
   `ZOOM_HOST` is required: Zoom's own docs say Server-to-Server apps must name the host user.

## 10. Notion

1. notion.so/profile/integrations → **New integration** → type **Internal** → copy the **Internal Integration Secret** (`ntn_…`).
2. Make a page "CommitmentOS reports". On that page: **••• → Connections → add your integration**.
3. Copy the page link. The 32-character code at the end is the page ID.
4. In `.env`:
   ```
   NOTION_TOKEN=ntn_...
   NOTION_PARENT_PAGE_ID=<the 32-character code>
   ```

## 11. Security (recommended)

```
REQUIRE_2FA_ROLES=hr
```
HR then has to set up an authenticator app (Google Authenticator, Microsoft Authenticator) at first sign-in.

---

## When something fails

| check.bat says | Fix |
|---|---|
| MongoDB can't connect | Local: start the "MongoDB" service in Windows Services. Atlas: add your IP in Network Access; check the password in the URI. |
| Gemini rejected the API key | Make a new key at aistudio.google.com/apikey; no spaces around it in `.env`. |
| Ollama isn't running | Open the Ollama app, or run `ollama serve`. |
| Google `redirect_uri_mismatch` | The redirect URI in Google must be exactly `http://localhost:5173/api/gmail/callback`. Open the app at `localhost`, not `127.0.0.1`. |
| Google `access_denied` | Add that Gmail address under Audience → Test users. |
| Jira 401 | Token or email wrong; make a new token. |
| Slack `invalid_auth` | Reinstall the app and copy the `xoxb-` token again. |
| Slack buttons do nothing | `SLACK_APP_TOKEN` (`xapp-`) missing or without `connections:write`. |
| Microsoft `AADSTS50011` | The redirect URI in Entra must be exactly `http://localhost:5173/api/teams/callback`, platform Web. |
| Microsoft "needs admin approval" | Your tenant blocks user consent; see step 7. |
| Zoom `ZOOM_HOST is empty` or "no user" | Set `ZOOM_HOST` to your Zoom sign-in email. |
| Notion "can't see the parent page" | Add the integration under the page's Connections. |
