# CommitmentOS AI 2

A clean rebuild of CommitmentOS that runs on your own computer (localhost, no Docker). It is built in phases, and every phase is a complete, working app.

| Phase | What it adds | Status |
|---|---|---|
| 1 | Sign-in with employee ID, email or phone; four roles (Employee, Team Lead, Manager, HR), each with its own dashboard and pages | Done |
| 2 | Gmail: AI reads new work email and turns requests, meetings and deadlines into simple tasks on a calendar | Done |
| 3 | One calendar with tasks, Google Calendar, leave and holidays; leave requests with approval; HR holiday list | Done |
| 4 | Excel/CSV import of holidays and leave: the AI reads the sheet, every row is checked, HR adds it to everyone's calendar | Done |
| 5 | Delegation and follow-ups: leads assign tasks, people post updates, automatic reminders, overload warnings, notification bell | Done |
| 6 | Meeting scheduler: free slots from everyone's Google Calendar (free/busy only), organizer approves before invites | Done |
| 7 | Jira sync: issues into My tasks and the calendar, sprint workload on dashboards | Done |
| 8 | AI assistant chat over your own data; asks before changing anything | Done |
| 9 | AI engine: Gemini or local Ollama, LangGraph pipeline, n8n events and task intake | Done |
| 10 | Projects: members, Kanban, milestones and timeline, Jira link, health and AI report | Done |
| 11 | Planning from the research paper: capacity and load, who-should-take-it score, my plan, leave handover, miss rate | Done |
| 12 | Slack and Microsoft Teams: notifications with buttons, daily digest, chat messages into tasks, assistant in Slack | Done |
| 13 | Go live: one-click check of every real connection (`check.bat`, Integrations page) | Done |
| 14 | Timesheets: weekly hours, submit and approve, planned vs actual effort | Done |
| 15 | Reports: weekly trends, people, sprints, Excel and PDF export | Done |
| 16 | More integrations: Outlook mail and calendar, Zoom links, Google Drive, Notion | **Done** |

The earlier version lives in the separate `commitmentos-ai-` repository; this repository is the new version, built from scratch.


> **Connecting real accounts?** Follow [SETUP_KEYS.md](SETUP_KEYS.md): where to get every key, and the exact lines for `backend/.env` (never paste keys in chat or code).

## What you need

- **Python 3.11 or newer** — https://www.python.org/downloads/ (tick "Add python.exe to PATH")
- **Node.js 20 or newer (LTS)** — https://nodejs.org/
- **MongoDB**, one of:
  - **MongoDB Community Server** on your computer — https://www.mongodb.com/try/download/community (install it "as a Service"; the address is then `mongodb://localhost:27017`), or
  - a free **MongoDB Atlas** cluster — copy its connection string, and in Atlas → Network Access add your current IP address.

## Run it (Windows)

1. Open the project folder and double-click **`setup.bat`** (first time only). It installs everything and creates `backend\.env` with a random session secret.
2. If you use Atlas, open `backend\.env` in Notepad and set `MONGODB_URI=` to your connection string. For a local MongoDB, leave it as it is.
3. Double-click **`start.bat`**. Two windows open (API and website) and your browser opens http://localhost:5173.

On macOS or Linux: `./setup.sh` once, then `./start.sh`.

Keep `backend\.env` private. It is ignored by git; never paste its contents into chat, GitHub or screenshots.

## First use

1. The first time the app sees an empty database it shows **Set up your organisation**. Create the first **HR** account there. This page disappears once any account exists.
2. As HR, open **Employees → Add employee**. Add Managers first, then Team Leads (choose their Manager), then Employees (choose their Team Lead; the Manager fills in by itself).
3. Each new person gets a **temporary password**, shown to HR once. Give it to them privately. On first sign-in they must choose their own password.
4. Anyone can sign in with their **employee ID, work email or phone number** (with or without +91 or spaces).

There is no sample data: everything you see comes from the people HR adds.

## What each role sees

| Role | Dashboard | Other pages |
|---|---|---|
| **Employee** | Their Team Lead and Manager with contact details, their teammates | My team, My profile |
| **Team Lead** | Team size, new joiners, who hasn't signed in yet, their team list, roles in the team, who they report to | My team, My profile |
| **Manager** | Headcount, Team Leads, members per team, departments, people with no Team Lead | My teams, My profile |
| **HR** | Active accounts, new joiners, temporary passwords pending, locked accounts, people by role and department, recent account activity | Employees (add, edit, reset password, deactivate/reactivate), Sign-in activity, My profile |

Each person only receives the data their role allows; the server checks this on every request, not just the menu.

## Connect Google (Gmail + Calendar) and AI

Phase 1 works without this. To turn on email-to-tasks, the person who runs CommitmentOS does these steps once. Put every value into `backend\.env` yourself with Notepad. Don't paste keys into chat, GitHub or screenshots.

**1. Google Cloud (for Gmail)** — https://console.cloud.google.com
1. Create a project (for example "CommitmentOS").
2. **APIs & Services → Library**: enable the **Gmail API** and the **Google Calendar API**.
3. **Google Auth Platform → Branding / Audience** (called "OAuth consent screen" in older menus): app name "CommitmentOS", your email as support and developer contact, user type **External**. Leave it in **Testing**.
4. **Audience → Test users**: add the Gmail address of every person who will connect (up to 100).
5. **Data access**: add the scopes `https://www.googleapis.com/auth/gmail.readonly` and `https://www.googleapis.com/auth/calendar.events`.
6. **Clients → Create client**: type **Web application**. Under **Authorised redirect URIs** add exactly:
   `http://localhost:5173/api/gmail/callback`
7. Copy the **Client ID** and **Client secret** into `GOOGLE_CLIENT_ID=` and `GOOGLE_CLIENT_SECRET=` in `backend\.env`.

**2. Gemini (for the AI)** — https://aistudio.google.com/apikey
1. Press **Create API key** and copy it into `GEMINI_API_KEY=` in `backend\.env`.
2. `GEMINI_MODEL=gemini-flash-latest` uses Google's current Flash model. If Google renames it and the Email page says the model wasn't found, set it to the Flash model listed in AI Studio.

**3.** Run `setup.bat` again (it adds the new settings and an encryption key to `.env` without touching your values), then `start.bat`.

Then each person opens **Email → Connect Google**, picks their Google account and ticks both boxes (Gmail and Calendar). Anyone who connected in Phase 2 presses **Give the missing access** once to add Calendar. Always open the app at **http://localhost:5173** (not 127.0.0.1), or Google sends you back to an address where you're not signed in.

What happens next:
- The first check reads the last 3 days of the inbox; after that, new mail every 10 minutes (`GMAIL_SYNC_MINUTES`), or when you press **Check now**. Promotions, social and forum mail are skipped.
- Gemini reads each email and writes simple tasks with a due date and time when the email gives one. Newsletters and personal mail get no tasks.
- Tasks appear in **My tasks** (calendar and list). You can tick them off, edit them, or add your own.
- Team Leads and Managers see only how many tasks each person has, never the titles or emails. HR sees how many people have connected Gmail.

Good to know:
- Access is read-only. CommitmentOS can't send, delete or change mail.
- The full email text is kept only until the AI has read it, then deleted. The subject, sender and a one-line summary stay.
- While the Google app is in **Testing**, Google ends the access after 7 days and people need to press Connect Gmail again. Keeping it longer means publishing the app and going through Google's review for Gmail access.
- **Disconnect** removes Google access and the stored emails. Tasks stay.
- On Gemini's free tier, Google may use what you send it to improve its products. Use a paid key for company mail.

## Calendar, leave and holidays (Phase 3)

**Calendar page** shows, for each person: their tasks, their Google Calendar events, their leave, their team's leave and the holidays. Each kind can be switched on or off.

- Google Calendar events are read for the last 14 days and the next 90, on connect, every 10 minutes and with **Refresh**. Declined and cancelled events are left out. Only the owner sees them.
- A task with a date can be added to Google Calendar with the calendar-plus button. If it clashes with an existing event, you're asked first; nothing is double-booked without your OK. Editing, finishing or deleting the task updates or removes that event.
- "Add new dated tasks to Google" (off by default) adds them automatically, but still skips any that clash and marks them.
- "Add my approved leave" (on by default) puts approved leave in your Google Calendar as an all-day event.
- CommitmentOS only ever changes or deletes events it created itself.

**Leave page**
- Anyone applies with a type, dates (or half a day) and a reason. Weekends and holidays aren't counted.
- It goes to their Team Lead, else their Manager, else HR. A Team Lead's leave goes to their Manager.
- Approvers see a **To approve** tab and a banner on the dashboard. Declining needs a short reason, which the person sees.
- Teammates see who's away and when, never the reason or pending requests.
- Approved leave can be cancelled until it's over.

**Holidays page**: everyone sees the list; HR adds and removes holidays. Optional holidays show on the calendar but still count as working days.

## Import holidays and leave from Excel (Phase 4)

HR opens **Import from Excel**, picks what the file is (or lets the AI decide) and drops in an `.xlsx` or `.csv` file (up to 2 MB and 500 rows). Old `.xls` files need to be saved as `.xlsx` first.

- **Holiday list:** a date and a name per row. Title rows, totals, dates in words ("1st May"), ranges ("29 Oct – 30 Oct", one holiday per day) and "RH"/"Optional" for restricted holidays are handled.
- **Leave sheet:** employee ID, email or name; from and to dates; and optionally the type (CL, SL, EL/PL, WFH, comp off, LOP), half day and reason. Imported leave counts as approved by the HR person who imported it, and goes to each person's Google Calendar if they allow that.
- Dates are read day first (03/04/2027 is 3 April). A year that's missing is taken as this year (or next year, for lists made in November or December).

How it's read and checked:
1. A rule-based reader finds the columns by their headings. It works without any AI key.
2. If `GEMINI_API_KEY` is set, Gemini also reads the sheet, which copes with messy layouts and odd headings.
3. Every row from either reader is checked again: real dates, sensible years, a name for each holiday, an employee who exists (a name shared by two people needs their ID), no clash with existing holidays or leave, and no days that are all weekends or holidays.
4. Where the AI and the sheet disagree on a date, the row is marked **Check this** and is left unticked. It's only added if HR ticks it.

Nothing is saved until HR presses **Add to calendar**. Every import can be undone from **Earlier imports**, which removes exactly what it added (and the Google Calendar events for imported leave). Templates for both kinds of file can be downloaded from the page.

## Delegation and follow-ups (Phase 5)

**Delegate page** (Team Leads, Managers, HR)
- Assign a task to anyone you manage: a Team Lead to their team, a Manager to their Team Leads and those teams, HR to anyone.
- The picker shows each person's open tasks. Someone with at least 6 open tasks and 1.5× the team average, or 3+ overdue, is marked **Overloaded**.
- If the due date falls on the person's approved leave, you're asked before it's assigned.
- The list shows status (not started, in progress, blocked, done), overdue, the latest update and "no update for 3+ days". You can remind them (once per 12 hours), change the task or its date, move it to someone else, or cancel it. They're told each time.
- **Summarise with AI** gives a short plain status of what you assigned and practical next steps. It only uses tasks you assigned.

**For the person doing the task**
- Assigned tasks show in My tasks and on the calendar with "From <name>".
- They post updates (not started, in progress, blocked with a reason, done) with a short note; whoever assigned it is notified. They can't change or delete the task itself.

**Automatic follow-ups** (every 15 minutes, `FOLLOWUP_MINUTES`; each reminder is sent once)
- A day before and on the due date: a reminder to the person.
- Overdue assigned tasks: a reminder to the person and a note to whoever assigned it, once a day for up to 3 days.
- No update on an assigned task for 3 days: a nudge to the person.
- Leave waiting more than 2 days: a reminder to the approver.

**Bell**: everyone gets notifications in the app's header: tasks assigned, changed or cancelled, updates, reminders, leave requests and decisions. They are in-app only; nothing is emailed.

## Meeting scheduler (Phase 6)

**Meetings page**, for everyone:
1. Pick people from those you work with and mark each one **Required** or **Optional**. You're always included. Choose the length and a date range of up to 14 days.
2. **Find times** re-reads everyone's Google Calendar and suggests up to 9 times: weekdays inside working hours (`WORK_START`/`WORK_END`, default 09:30–18:30), skipping holidays and approved leave. Times where every required person is free come first.
3. Each suggestion shows a dot per person: free, busy, on leave, or "calendar not connected". Only free or busy is ever used. Nobody sees what's in anyone else's calendar.
4. Pick a time, add a title, agenda, room and (optionally) a Google Meet link, and press **Send invites**. Nothing is booked before that.
   - Right before booking, everyone's calendar is read again. If a required person has become busy or the day is a holiday, you're asked before anything is sent.
   - If your Google Calendar is connected, the meeting is created there with everyone as guests, so Google sends the real invitations. Otherwise it's booked in CommitmentOS only and you're told that.
5. Invitees get a notification, see it on their Calendar page and dashboard, and answer Yes / Maybe / No. The organizer is told. People without a connected calendar are treated as busy at meetings already booked here.
6. The organizer can cancel; the Google event is removed with notices to the guests.

## Jira (Phase 7)

CommitmentOS reads Jira Cloud with one API token and never changes anything in Jira.

1. Sign in to Jira with an account that can see the projects you want (a shared "bot" account is best).
2. Create an API token at https://id.atlassian.com/manage-profile/security/api-tokens.
3. In `backend\.env` set `JIRA_BASE_URL=https://yourcompany.atlassian.net`, `JIRA_EMAIL=` that account's email and `JIRA_API_TOKEN=` the token. Optionally change `JIRA_JQL` (default: open issues plus anything finished in the last 14 days). Restart.

What happens:
- Every 15 minutes (`JIRA_SYNC_MINUTES`) issues are read with Jira's search API (`/rest/api/3/search/jql`).
- Each assignee is matched to an employee by email, or by exact name when Jira hides emails. HR fixes or sets matches on the **Jira** page; issues of people who aren't matched aren't shown to anyone.
- Matched issues appear in that person's **My tasks** and calendar as read-only tasks ("NP-101: …", with status, sprint, priority and due date, and a link to Jira). To change one, change it in Jira.
- Reassigning an issue in Jira moves the task to the new person on the next sync; issues that leave the search disappear.
- **Sprint workload**: Team Leads and Managers see, for each active sprint, every person they lead with to do / in progress / done, story points and overdue issues. HR sees everyone. It's also on their dashboard.

## AI assistant (Phase 8)

The **Assistant** page answers plain questions like "what's due this week?", "who's away on Friday?", "how is my team doing?", "how's the sprint going?" or "find 30 minutes with Arjun tomorrow". It needs `GEMINI_API_KEY`.

- It uses Gemini with tools that read the person's own data through the same rules as the rest of the app: their tasks, calendar, meetings, leave, holidays, the people they can see, and free/busy for meetings. Team Leads, Managers and HR also get team workload and sprint progress (counts, plus the tasks they assigned themselves).
- It can **propose** adding a task, marking a task done, applying for leave, assigning a task (leads) or booking a meeting. Each proposal appears as a card. Nothing happens until the person presses **Confirm**, and the same checks as the normal pages apply: approvals, leave on the due date, meeting clashes. Proposals expire after 30 minutes and can only be confirmed once, by the person who asked.
- Names are matched against people you can see; if a name fits more than one person it asks which one.
- Text from emails, Jira and colleagues is passed to the model as data, with an instruction never to follow orders found in it. Gemini only ever *suggests* a change; the app makes it after your Confirm.
- The chat is kept only in your browser tab. Nothing from it is stored on the server except unconfirmed proposals.

## AI engine, LangGraph and n8n (Phase 9)

**Gemini or Ollama.** Set `AI_PROVIDER=ollama` in `backend\.env` to run every AI feature (email reading, imports, summaries, the assistant) on your own computer with Ollama: nothing leaves the laptop.
1. Install Ollama from https://ollama.com and run `ollama pull qwen3:8b` (fits an 8 GB GPU; `qwen3:4b` is faster).
2. In `backend\.env`: `AI_PROVIDER=ollama`, `OLLAMA_MODEL=qwen3:8b`. Restart.
3. If Ollama isn't running and a Gemini key is set, CommitmentOS uses Gemini instead (`AI_FALLBACK_TO_GEMINI=true`); set it to `false` to never send anything to Google.
HR's **Integrations** page shows which AI is used, whether Ollama is running and whether the model is installed.

**LangGraph pipeline.** Email (and Slack and Teams messages) goes through a small LangGraph graph: *triage* skips mailing lists, bulk mail and automated senders without calling the AI → *extract* (one AI call) → *validate* (every date, time and field checked) → *dedupe* (drops tasks you already have open).

**n8n.** Every notification (task assigned, reminders, leave decisions, meetings…) is also sent as an event to n8n, and n8n can create tasks.
1. Run n8n without Docker: `npx n8n` (Node.js 20+). It opens at http://localhost:5678. To check event signatures in a Code node, start it with `set NODE_FUNCTION_ALLOW_BUILTIN=crypto` first (PowerShell: `$env:NODE_FUNCTION_ALLOW_BUILTIN="crypto"`).
2. In n8n: **Import from file** → `n8n/commitmentos-events.json`. It has two flows: *CommitmentOS event → Verify signature → your action*, and *Every Friday 10:00 → Create task in CommitmentOS* (a timesheet reminder).
3. Activate it, copy the webhook's Production URL (`http://localhost:5678/webhook/commitmentos`) into `N8N_WEBHOOK_URL`. Paste `N8N_SECRET` from `backend\.env` into the Verify signature node. For task creation, add an n8n *Header Auth* credential: name `X-CommitmentOS-Key`, value = `N8N_INTAKE_KEY`.
4. `setup.bat` creates `N8N_SECRET` and `N8N_INTAKE_KEY` for you. **Send test event** on the Integrations page checks the connection.

Each event is a JSON body `{id, event, at, data}` with headers `X-CommitmentOS-Event` and `X-CommitmentOS-Signature: sha256=<HMAC of the body with N8N_SECRET>`. Tasks are created with `POST /api/integrations/tasks` (header `X-CommitmentOS-Key`), body `{employee, title, details, due_date, due_time, priority, source_label}`; `employee` is an employee ID or work email.

**Jira demo labels.** Jira issues with no assignee but a label like `owner-meera-iyer` now go to the employee named "Meera Iyer" (`JIRA_OWNER_LABEL_PREFIX`).

## Projects (Phase 10)

Team leads, managers and HR create projects from **Projects → New project**: name, dates, members and, if you like, a Jira project key. Members are told by a notification.

- **Board.** Four columns: To do, In progress, Review, Done. Drag a card or use its column menu (works with a keyboard). Members can add tasks and move cards; they can delete tasks they added, and the owner and HR can delete any. A project task with a person shows in that person's **My tasks** and calendar; marking it done there moves the card to Done.
- **Jira link.** With a Jira key (e.g. `COM`), that project's synced Jira issues appear on the board as read-only cards in the matching column, and count towards progress and health. Change them in Jira.
- **Milestones and timeline.** Add milestones with dates and tie tasks to them. The timeline shows the project span, milestones, today, and every task with a due date by person. The owner is reminded the day before a milestone and when one is missed.
- **Health.** Green, amber or red from: late milestones, end date passed, overdue tasks (Jira too), blocked tasks, tasks with no one, members with too much open work, milestones due this week.
- **AI report.** **Write report** on *Health & report* writes this week's status (headline, done, next, risks, decisions needed) from the board, milestones and Jira, with Gemini or Ollama. The last 10 are kept.
- Team leads and managers see projects owned by them or by people they manage; members see projects they're in; HR sees all. A **My projects** card is on the dashboard.

## Planning (Phase 11, from the research paper)

The **Planning** page puts the paper's planning core into the app. It is plain Python with no AI calls (`backend/app/planning.py`), so every number can be checked.

| Paper | In the app |
|---|---|
| Eq. 1, unified commitment | Every task, from Gmail, Jira, a lead, a project, n8n or typed in, has an owner, requester, source, due date, effort in hours (ĥ) and skill (k). Effort: the task's own estimate, else Jira story points × `HOURS_PER_POINT`, else a default. The AI also guesses effort for tasks it finds in email. |
| Eq. 2, capacity | Cap = H × working days − leave hours. H = working hours minus lunch (8 h by default). Weekends and HR's holidays are not working days. |
| Eq. 3, load | Load = (open work + meeting hours) ÷ Cap. Meetings come from Google Calendar and meetings booked here, inside working hours only. Over 100% means more is promised than the time holds. |
| Eq. 4, delegation score | S = w₁·skill + w₂·free of meetings/leave + w₃·spare capacity + w₄·on-time record. Weights from the paper's tuning by default (0.40, 0.10, 0.50, 0.00); `DELEGATION_WEIGHTS=default` uses (0.40, 0.25, 0.25, 0.10). |
| Eq. 5, reliability | (on-time + 4) ÷ (finished + 5) over 90 days, so a newcomer starts at 0.8. |
| Eq. 6 and the other measures | Share finished late and average days late (90 days), share of people overbooked this week, spread of load (coefficient of variation). |
| Algorithm 1, leave handover | When leave is approved, work that can't be finished before it starts and is due no later than two days after the person returns is listed for the approver, with the best-scoring colleague (+0.5 h for the handover). Nothing moves until the approver presses **Hand over**. Jira items are reassigned in Jira. |
| Sec. IV-E, planner | **My plan** places your open work into free time: earliest due date first, a task is placed only if all of it fits before its due date (so one impossible task can't push others out), then the rest is placed and marked late. At most `DAILY_FOCUS_CAP_HOURS` of task work a day, around meetings, lunch and leave. |

- **Team load** (leads, managers, HR): hours only, never event titles. Click a person's skills to set them (0 = none, 1 = expert).
- **Who should take it?** and **Who fits best?** on Delegate rank your team with the score and say why for each person.
- The assistant can answer "plan my week", "how loaded is my team?" and "who should take the API task?".

## Slack and Teams (Phase 12)

Everything runs on localhost: Slack talks to the app over **Socket Mode** (an outgoing websocket), and Teams messages go through a **Teams Workflow**. No public URL, no Azure hosting.

| | Slack | Microsoft Teams |
|---|---|---|
| Your notifications | DM from the CommitmentOS bot. Leave requests have **Approve / Decline**; assistant suggestions have **Do it / Cancel**. | Card from the Flow bot via your Teams Workflow, with an **Open CommitmentOS** link. |
| Daily digest (weekdays) | Posted to `SLACK_DIGEST_CHANNEL` | Posted where your Workflow sends `kind = digest` |
| Chat → tasks | Messages in `SLACK_READ_CHANNELS` that @mention someone become tasks for that person (same LangGraph pipeline as email) | Each person signs in with Microsoft on **My profile**; new messages others send them in Teams chats become tasks |
| Ask the assistant | `/commitment what's due this week?` or DM the bot. Same tools and permissions as in the app. | Not available: a Teams bot needs a public endpoint. Use the app or Slack. |

People are matched by **work email** (Slack profile email = CommitmentOS email). Each person can switch Slack or Teams off on **My profile**. Buttons run as the person who presses them, with the app's own rules (only someone's approver can approve their leave). The digest shows counts, names of people away, and project health, never task titles.

### Set up Slack (about 5 minutes)
1. Go to <https://api.slack.com/apps> → **Create New App** → **From a manifest** → pick your workspace → paste `slack/manifest.json` → **Create**.
2. **Basic Information → App-Level Tokens → Generate**, scope `connections:write`. Put the `xapp-…` token in `SLACK_APP_TOKEN` in `backend\.env`.
3. **Install App → Install to Workspace**. Put the `xoxb-…` Bot User OAuth Token in `SLACK_BOT_TOKEN`.
4. Optional: channel IDs in `SLACK_DIGEST_CHANNEL` and `SLACK_READ_CHANNELS`, and `/invite @CommitmentOS` in those channels.
5. Restart the backend. HR: **Integrations → Send me a test message**.

### Set up Teams messages (Teams Workflow)
1. In Teams: **Workflows → New flow → Create from blank** (or Power Automate), trigger **When a Teams webhook request is received** (who can trigger: anyone). Copy its URL into `TEAMS_WORKFLOW_URL`.
2. Add **Condition**: `triggerBody()?['kind']` is equal to `dm`.
   - **Yes:** **Post card in a chat or channel** → Post as *Flow bot*, Post in *Chat with Flow bot*, Recipient `triggerBody()?['recipient']`, Adaptive Card `triggerBody()?['attachments'][0]['content']`.
   - **No:** **Post card in a chat or channel** → Post in *Channel* (pick your team and channel), same Adaptive Card.
3. Save, restart the backend, and use **Send me a test message**. The app can only see that the Workflow accepted the post, so check Teams to confirm it arrived.

### Set up reading Teams chats (Microsoft sign-in)
1. <https://entra.microsoft.com> → **App registrations → New registration**. Redirect URI (Web): `http://localhost:5173/api/teams/callback`.
2. **API permissions → Microsoft Graph → Delegated**: `Chat.Read`, `User.Read`, `offline_access`. `Chat.Read` may need an admin to grant consent in your company.
3. **Certificates & secrets → New client secret**. Put the Application (client) ID and the secret's value in `MS_CLIENT_ID` and `MS_CLIENT_SECRET`.
4. Restart. Each person: **My profile → Connect Teams**. The app reads new messages every `TEAMS_SYNC_MINUTES` (the first time, the last 2 days).

## Timesheets (Phase 14)

- **My week:** a grid of your tasks, projects and "Other" rows (meetings, support…) against Monday to Sunday. Hours are in quarter hours; you can't log future days, more than 24 h a day, or time older than two months. Weekends, holidays and your approved leave show as "off".
- **Submit week** sends it to the person who approves your leave (Slack gets an **Approve** button). Days under your usual hours are flagged to the approver but don't block you. A submitted week is locked; **Withdraw** it to change it. A week sent back reopens with the reason; an approved week is locked unless your approver reopens it.
- **Approvals** (leads, managers, HR): weeks waiting for you, who hasn't submitted last week, and **Send back** with a reason.
- **Planned vs actual:** per project (sum of estimates vs hours logged), per person (task, project and other hours) and how real work compares to estimates on finished tasks.
- Logged hours feed the planner: a task's remaining effort is its estimate minus hours logged, so My plan, load and who-should-take-it use real progress.

## Reports (Phase 15)

**Reports** shows weekly trends for the people you can see: yourself (employee), your team (team lead, manager) or everyone (HR). You can narrow it to one person.
- Tasks created and finished, share finished late and average days late (the paper's Eq. 6), hours logged, approved leave days, and average load.
- Load is recorded once a day for everyone from the day this phase is installed, so that line starts then. Everything else covers the whole history.
- A people table, where work came from (email, Jira, Slack…), and Jira sprint progress.
- **Excel**: Summary, Weekly (with charts), People, Sprints and Sources sheets. **PDF**: one page with the key numbers, two charts and the people table.

## More integrations (Phase 16)

| | What it does | Set up (keys go in `backend\.env` only) |
|---|---|---|
| **Outlook mail** | New inbox mail goes through the same AI pipeline as Gmail and becomes tasks | Same Microsoft app as Teams. Add **Mail.Read** under API permissions. `MS_FEATURES` must include `mail`. |
| **Outlook calendar** | Busy time counts in load, planning and the meeting finder; events show on Calendar (titles stay private) | Add **Calendars.Read**. `MS_FEATURES` must include `calendar`. |
| **Zoom** | Choose "Zoom" as the video call when booking a meeting; the link goes in the invite and is cancelled with the meeting | Zoom App Marketplace → **Develop → Build App → Server-to-Server OAuth**, scope `meeting:write:meeting:admin`, activate. Put Account ID, Client ID and Client Secret in `ZOOM_ACCOUNT_ID`, `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET`. Optional `ZOOM_HOST` = host's Zoom email. |
| **Google Drive** | **Save to Drive** on Reports makes a Google Sheet (or PDF) in your Drive | Google Cloud → enable the **Google Drive API**. People who connected Google before must reconnect once and tick Drive. The app can only see files it created (`drive.file`). |
| **Notion** | **Send to Notion** on Reports and on a project's *Health & report* tab creates a new page | notion.so/profile/integrations → **New integration** → copy the secret into `NOTION_TOKEN`. Open the parent page → ••• → **Connections** → add it. Put the page link or ID in `NOTION_PARENT_PAGE_ID`. |

`MS_FEATURES` (default `chat,mail,calendar`) decides what Microsoft sign-in asks for. People who connected before a feature was added see a note on **My profile** asking them to reconnect. **Check all connections** (and `check.bat`) also checks Zoom and Notion.

## Extras (Phase 19)

- **Your week** (Dashboard): what you finished, what's overdue and due next, hours logged and how full your plan is, all counted from your own data. **Reword with AI** only rewrites those numbers; it can't add new ones.
- **Draft reply** (Email): the AI drafts a reply to one of your emails in the tone you pick. It's saved in the app and you copy it into Gmail or Outlook. CommitmentOS never sends mail.
- **From meeting notes** (My tasks): paste notes, the AI lists your action items, you tick the ones to add. Nothing is saved until you choose. Without AI it picks lines that look like actions.
- **GitHub pull request** on a task: paste the PR link in the task (only `https://github.com/owner/repo/pull/N` links are accepted). The task shows "PR #N".
- **What if this task moved?** (Planning → Team load): pick a task you gave out and a person to see both people's load before and after. Nothing moves.
- **Burnout risk** (Planning → Team load): flagged when someone was over capacity on most of the last 14 tracked days, or their open work is 125% of their time now.
- **Voice input**: the microphone button in Add task (Chrome and Edge).
- **Menu language**: English, हिन्दी or தமிழ் from the account menu. Only menus are translated for now.
- **Checks on GitHub**: every pull request runs the backend tests and the website build (`.github/workflows/ci.yml`). It uses no keys.
- Fix: Outlook mail no longer breaks the Email page, and opens in Outlook.

## On your phone (Phase 18)

The app works on phone screens: a tab bar at the bottom (Home, Tasks, Time, Calendar, or Approvals for Team Leads, Managers and HR, and More for every other page), timesheets one day at a time with big number boxes, an **Approvals** page with leave and timesheets together, and a notice when you're offline.

**Open it on your phone and install it**

1. Laptop and phone on the same Wi-Fi.
2. Run `start-phone.bat` (Windows) or `./start-phone.sh`. Windows may ask to let Node.js through the firewall: allow **Private networks** only.
3. The Phone window shows `Network: https://192.168.x.x:5174`. Open that on your phone.
4. The phone warns that the connection isn't private, because the certificate was made on your laptop. Tap **Advanced → Continue**.
5. Sign in. On Android Chrome: menu → **Install app**. On iPhone Safari: Share → **Add to Home Screen**.

Notes:
- While phone mode runs, anyone on the same Wi-Fi can reach the sign-in page, so use it on a network you trust and keep two-step sign-in on for HR.
- Connect Google, Microsoft and Slack accounts from the laptop (their sign-in pages return to `localhost`). Once connected, everything shows on the phone too.
- The installed app keeps only its own files on the phone (no tasks, mail or other data). Without a connection it opens and says you're offline.
- `start.bat` is unchanged and stays on `localhost` only.

## Security hardening (Phase 17)

- **Two-step sign-in.** On **My profile → Two-step sign-in**, scan the QR code with any authenticator app (Google Authenticator, Microsoft Authenticator, 1Password…) and type the 6-digit code. You get 8 one-time recovery codes; save them. After that, signing in asks for the code from your phone.
- **Required for some roles.** Set `REQUIRE_2FA_ROLES=hr` (or `hr,manager`) in `backend/.env`. People in those roles are taken to a setup page after signing in and can't use the app until it's on. They can't turn it off.
- **Lost phone.** Use a recovery code. If those are gone too, HR uses **Reset two-step sign-in** on Employees (after checking it's really them).
- **Where you're signed in.** My profile lists every device with its last activity. Sign out one, or all others. HR can **Sign out everywhere** for anyone.
- **Too many failures from one network.** After `IP_MAX_FAILURES` (default 20) failed sign-ins in `IP_WINDOW_MINUTES` (15) from one address, sign-in is paused for that address.
- **Your data.** My profile → **Download my data** gives a zip of everything the app holds about you (no passwords, keys or tokens).
- **Former employees.** After deactivating someone, HR can **Remove personal data**: their connected accounts, mail, chat and calendar copies, notifications and the tasks made from them are deleted, and their name and email are replaced. Timesheets and approvals stay, anonymously. Type their employee ID to confirm; it can't be undone.
- The server sends security headers (no framing, no sniffing, no caching of API answers).

## Security in Phase 1

- Passwords are hashed with Argon2; nobody, including HR, can see a password.
- Sessions are an httpOnly cookie (8 hours). Changing a password, a role change, a reset or deactivation signs the person out everywhere.
- 5 wrong passwords lock the account for 15 minutes; HR can reset it sooner.
- Every sign-in, failed sign-in and account change is written to the audit log, visible to HR.
- The last HR account can't be demoted or deactivated, and a Team Lead or Manager who still has people reporting to them can't be removed until those people are moved.

## Tests

```
cd backend
.venv\Scripts\python -m pytest -q      (Windows)
.venv/bin/python -m pytest -q          (macOS/Linux)
```

The 51 backend tests run on an in-memory stand-in for MongoDB (mongomock), so they need no database. The Phase 2–9 tests replace Google, Gemini, Ollama, n8n and Jira with fake replies. None of them test a real MongoDB, Google account, Gemini key, Ollama, n8n or Jira site.

`backend/tests/mock_server.py` starts the API on that in-memory stand-in for checking the screens. It is **for testing only**: nothing is saved, and it must not be used for real work.

## Folder layout

```
commitmentos-ai-2/
  backend/   FastAPI + MongoDB API (app/, tests/)
  frontend/  React + TypeScript + Tailwind website
  setup.bat, start.bat, setup.sh, start.sh
```
