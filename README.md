# CommitmentOS AI 2

A clean rebuild of CommitmentOS that runs on your own computer (localhost, no Docker). It is built in phases, and every phase is a complete, working app.

| Phase | What it adds | Status |
|---|---|---|
| 1 | Sign-in with employee ID, email or phone; four roles (Employee, Team Lead, Manager, HR), each with its own dashboard and pages | **This branch** |
| 2 | Gmail: AI reads work email and turns requests into simple tasks | Next |
| 3 | Calendar: tasks, leave and holidays on one calendar (Google Calendar sync) | Planned |
| 4 | Excel import of leaves and holidays (dates + reason), checked by AI and placed on the calendar | Planned |

The earlier version lives in the separate `commitmentos-ai-` repository; this repository is the new version, built from scratch.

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

The 14 backend tests run on an in-memory stand-in for MongoDB (mongomock), so they need no database. They are not a test of a real MongoDB server.

`backend/tests/mock_server.py` starts the API on that in-memory stand-in for checking the screens. It is **for testing only**: nothing is saved, and it must not be used for real work.

## Folder layout

```
commitmentos-ai-2/
  backend/   FastAPI + MongoDB API (app/, tests/)
  frontend/  React + TypeScript + Tailwind website
  setup.bat, start.bat, setup.sh, start.sh
```
