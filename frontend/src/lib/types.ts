export type Role = "employee" | "team_lead" | "manager" | "hr";

export interface User {
  id: string;
  employee_id: string;
  name: string;
  email: string;
  phone?: string | null;
  role: Role;
  role_label: string;
  department?: string | null;
  designation?: string | null;
  active: boolean;
  team_lead_id?: string | null;
  team_lead_name?: string | null;
  manager_id?: string | null;
  manager_name?: string | null;
  joined_on?: string | null;
  must_change_password?: boolean;
  must_setup_2fa?: boolean;
  twofa?: { enabled: boolean; required: boolean };
  twofa_enabled?: boolean;
  erased?: boolean;
  last_login_at?: string | null;
  locked?: boolean;
  created_at?: string | null;
}

export interface Contact {
  id: string; name: string; employee_id: string; email: string; phone?: string | null; designation?: string | null; role_label: string;
}

export interface AuditEntry {
  at: string; action: string; label: string; actor_name?: string | null; target_name?: string | null; detail?: string | null; ip?: string | null;
}

export type Priority = "low" | "medium" | "high";
export type TaskKind = "task" | "meeting" | "deadline" | "follow_up" | "review" | "leave";

export interface Task {
  id: string; title: string; details: string; kind: TaskKind; priority: Priority;
  due_date: string | null; due_time: string | null; status: "open" | "in_progress" | "blocked" | "done"; source: "gmail" | "manual" | "assigned" | "jira" | "automation" | "slack" | "teams" | "project" | "outlook";
  github_pr?: { url: string; repo: string; number: number } | null;
  jira_key?: string | null; jira_url?: string | null; jira_status?: string | null; jira_sprint?: string | null;
  assigned_by?: string | null; assigned_by_name?: string | null; updates?: { at: string; by: string | null; status: string | null; text: string | null }[];
  asked_by?: string | null; email_id?: string | null; email_subject?: string | null; email_from?: string | null;
  overdue: boolean; created_at?: string | null; completed_at?: string | null;
  in_google_calendar?: boolean; calendar_link?: string | null; calendar_conflicts?: { title: string; start_time: string | null; end_time: string | null }[];
}

export interface TaskCounts { open: number; overdue: number; due_today: number; due_week: number; done_7d: number }

export interface GmailStatus {
  gmail_configured: boolean; ai_configured: boolean; missing: string[]; redirect_uri: string; sync_minutes: number;
  connected: boolean; email: string | null; connected_at: string | null; last_sync_at: string | null; last_error: string | null;
  syncing: boolean; emails: number; work_emails: number; waiting: number;
  google_connected: boolean; calendar_connected: boolean; calendar_synced_at: string | null; calendar_error: string | null;
  push_tasks: boolean; push_leave: boolean;
}

export interface EmailItem {
  id: string; subject: string; from_name: string; from_email: string; received_at: string; snippet?: string;
  status: "pending" | "failed" | "analysed"; is_work?: boolean | null; category?: string | null; summary?: string | null;
  ai_error?: string | null; tasks: { id: string; title: string; status: string; due_date: string | null }[]; gmail_url: string | null; open_url?: string | null; source?: string;
}

export type LeaveType = "casual" | "sick" | "earned" | "wfh" | "comp_off" | "unpaid" | "other";
export interface Leave {
  id: string; user_id: string; name: string; type: LeaveType; type_label: string; start_date: string; end_date: string;
  half_day: boolean; days: number; status: "pending" | "approved" | "rejected" | "cancelled"; reason: string | null;
  approver_name: string | null; decided_by_name: string | null; decided_at: string | null; note: string | null; created_at: string | null;
  mine: boolean; in_google_calendar: boolean;
}
export interface Holiday { id: string; date: string; name: string; optional: boolean; weekday?: string }
export interface CalEvent { id: string; title: string; start_date: string; end_date: string; start_time: string | null; end_time: string | null; all_day: boolean; location?: string | null; link?: string | null; meet?: string | null; busy: boolean }
export interface CalLeave { id: string; user_id: string; name: string; mine: boolean; type: LeaveType; type_label: string; start_date: string; end_date: string; half_day: boolean; status: string }
export interface CalendarData {
  today: string; tasks: Task[]; events: CalEvent[]; leaves: CalLeave[]; holidays: Holiday[];
  meetings: { id: string; title: string; date: string; start: string; end: string; meet: string | null; organizer_name: string; response: string | null; mine: boolean; in_google: boolean }[];
  google: { connected: boolean; synced_at: string | null; error: string | null; push_tasks: boolean; push_leave: boolean; google_account: boolean };
}

export interface Notification { id: string; kind: string; title: string; body: string | null; link: string | null; read: boolean; created_at: string }
export interface DelegatedTask extends Task { assignee_id: string; assignee_name: string; last_update_at: string | null; stale: boolean; due_soon: boolean; nudged_at: string | null }
export interface TeamPerson { id: string; name: string; employee_id: string; designation?: string | null; role: string; open: number; overdue: number; due_today: number; due_week: number; done_7d: number; overloaded: boolean; on_leave_today: boolean }

export interface SprintPerson { name: string; todo: number; in_progress: number; done: number; points: number; points_done: number; overdue: number }
export interface Sprint { name: string; end: string | null; people: SprintPerson[]; total: Omit<SprintPerson, "name"> }
