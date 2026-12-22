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
