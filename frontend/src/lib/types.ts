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
  due_date: string | null; due_time: string | null; status: "open" | "done"; source: "gmail" | "manual";
  asked_by?: string | null; email_id?: string | null; email_subject?: string | null; email_from?: string | null;
  overdue: boolean; created_at?: string | null; completed_at?: string | null;
}

export interface TaskCounts { open: number; overdue: number; due_today: number; due_week: number; done_7d: number }

export interface GmailStatus {
  gmail_configured: boolean; ai_configured: boolean; missing: string[]; redirect_uri: string; sync_minutes: number;
  connected: boolean; email: string | null; connected_at: string | null; last_sync_at: string | null; last_error: string | null;
  syncing: boolean; emails: number; work_emails: number; waiting: number;
}

export interface EmailItem {
  id: string; subject: string; from_name: string; from_email: string; received_at: string; snippet?: string;
  status: "pending" | "failed" | "analysed"; is_work?: boolean | null; category?: string | null; summary?: string | null;
  ai_error?: string | null; tasks: { id: string; title: string; status: string; due_date: string | null }[]; gmail_url: string;
}
