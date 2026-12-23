import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Eraser, KeyRound, Lock, LogOut, Pencil, Plus, Search, ShieldCheck, ShieldOff, UserCheck, UserX, Users } from "lucide-react";
import { toast } from "sonner";
import { get, patch, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Role, User } from "@/lib/types";
import { fmtDate, fmtDateTime } from "@/lib/utils";
import { Avatar, Badge, Button, Card, Dialog, DialogContent, Empty, ErrorText, Field, Input, PageHeader, RoleBadge, Select, Spinner } from "@/components/ui";

interface Option { id: string; name: string; employee_id: string; manager_id?: string | null }
interface Options { team_leads: Option[]; managers: Option[]; departments: string[]; roles: { value: Role; label: string }[] }

export default function EmployeesPage() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const role = params.get("role") || "";
  const status = params.get("status") || "active";
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [temp, setTemp] = useState<{ user: User; password: string; reason: "created" | "reset" } | null>(null);
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 250); return () => clearTimeout(t); }, [q]);

  const qs = new URLSearchParams();
  if (debounced) qs.set("q", debounced);
  if (role) qs.set("role", role);
  if (status !== "all") qs.set("active", String(status === "active"));
  const list = useQuery({ queryKey: ["users", qs.toString()], queryFn: () => get<{ items: User[]; total: number }>(`/users?${qs}`) });
  const options = useQuery({ queryKey: ["user-options"], queryFn: () => get<Options>("/users/options") });

  const setParam = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };

  return (
    <div>
      <PageHeader title="Employees" description="Add people, give them a role and team, and manage their accounts."
        action={<Button onClick={() => setEditing("new")}><Plus />Add employee</Button>} />
      <Card>
        <div className="flex flex-wrap items-center gap-3 border-b p-4">
          <div className="relative min-w-56 flex-1">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, ID, email, phone or department" className="pl-9" aria-label="Search employees" />
          </div>
          <Select value={role} onChange={(e) => setParam("role", e.target.value)} className="w-40" aria-label="Filter by role">
            <option value="">All roles</option>
            {(options.data?.roles || []).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </Select>
          <Select value={status} onChange={(e) => setParam("status", e.target.value === "active" ? "" : e.target.value)} className="w-36" aria-label="Filter by status">
            <option value="active">Active</option><option value="inactive">Inactive</option><option value="all">All</option>
          </Select>
        </div>
        {list.isLoading ? <Spinner /> : list.error ? <p className="p-5 text-sm text-danger">{(list.error as Error).message}</p> :
          !list.data?.items.length ? <Empty icon={Users} title={debounced || role ? "No one matches these filters" : "No employees yet"} text={debounced || role ? undefined : "Add your first employee to get started."} /> : (
          <div className="overflow-x-auto">
            <table className="stack-table w-full text-sm">
              <thead className="bg-surface-2 text-left text-xs text-muted">
                <tr><th className="px-4 py-2.5 font-medium">Employee</th><th className="px-4 py-2.5 font-medium">Role</th><th className="px-4 py-2.5 font-medium">Reports to</th><th className="px-4 py-2.5 font-medium">Account</th><th className="px-4 py-2.5" /></tr>
              </thead>
              <tbody className="divide-y">
                {list.data.items.map((u) => <Row key={u.id} u={u} onEdit={() => setEditing(u)} onTemp={(password) => setTemp({ user: u, password, reason: "reset" })} />)}
              </tbody>
            </table>
            <div className="border-t px-4 py-2.5 text-xs text-muted">{list.data.total} {list.data.total === 1 ? "person" : "people"}</div>
          </div>
        )}
      </Card>
      {editing && options.data && (
        <EmployeeDialog user={editing === "new" ? null : editing} options={options.data} onClose={() => setEditing(null)}
          onCreated={(user, password) => { setEditing(null); setTemp({ user, password, reason: "created" }); }} />
      )}
      {temp && <TempPasswordDialog {...temp} onClose={() => setTemp(null)} />}
    </div>
  );
}

function Row({ u, onEdit, onTemp }: { u: User; onEdit: () => void; onTemp: (pw: string) => void }) {
  const qc = useQueryClient();
  const { user: me } = useAuth();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["users"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); qc.invalidateQueries({ queryKey: ["user-options"] }); };
  const reset = useMutation({
    mutationFn: () => post<{ temporary_password: string }>(`/users/${u.id}/reset-password`),
    onSuccess: (r) => { refresh(); onTemp(r.temporary_password); },
    onError: (e) => toast.error((e as Error).message),
  });
  const toggle = useMutation({
    mutationFn: () => post(`/users/${u.id}/status`, { active: !u.active }),
    onSuccess: () => { refresh(); toast.success(u.active ? `${u.name} was deactivated and signed out.` : `${u.name} can sign in again.`); },
    onError: (e) => toast.error((e as Error).message),
  });
  const reset2fa = useMutation({ mutationFn: () => post(`/users/${u.id}/reset-2fa`), onSuccess: () => { refresh(); toast.success(`${u.name}'s two-step sign-in was reset and they were signed out.`); }, onError: (e) => toast.error((e as Error).message) });
  const signOut = useMutation({ mutationFn: () => post<{ ended: number }>(`/users/${u.id}/sign-out-everywhere`), onSuccess: (r) => toast.success(`${u.name} was signed out of ${r.ended} place${r.ended === 1 ? "" : "s"}.`), onError: (e) => toast.error((e as Error).message) });
  const erase = useMutation({
    mutationFn: (confirm_employee_id: string) => post<{ name_now: string }>(`/users/${u.id}/erase`, { confirm_employee_id }),
    onSuccess: (r) => { refresh(); toast.success(`Personal data removed. Shown now as ${r.name_now}.`); }, onError: (e) => toast.error((e as Error).message),
  });
  const isMe = me?.id === u.id;
  return (
    <tr className={u.active ? "" : "opacity-60"}>
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <Avatar name={u.name} />
          <div className="min-w-0">
            <div className="font-medium">{u.name}{isMe && <span className="ml-1 text-xs text-muted">(you)</span>}</div>
            <div className="text-xs text-muted">{u.employee_id} · {u.email}{u.phone ? ` · ${u.phone}` : ""}</div>
          </div>
        </div>
      </td>
      <td className="px-4 py-3"><RoleBadge role={u.role} label={u.role_label} /><div className="mt-1 text-xs text-muted">{u.designation} · {u.department}</div></td>
      <td className="px-4 py-3 text-xs">
        {u.team_lead_name && <div>TL: {u.team_lead_name}</div>}
        {u.manager_name && <div className="text-muted">Mgr: {u.manager_name}</div>}
        {!u.team_lead_name && !u.manager_name && <span className="text-muted">—</span>}
      </td>
      <td className="px-4 py-3">
        <div className="flex flex-wrap gap-1">
          {u.twofa_enabled && <Badge tone="info"><ShieldCheck className="size-3" />2-step sign-in</Badge>}
          {u.erased ? <Badge>Data removed</Badge> : !u.active ? <Badge>Inactive</Badge> : u.locked ? <Badge tone="danger"><Lock className="size-3" />Locked</Badge> : u.must_change_password ? <Badge tone="warning">Temporary password</Badge> : <Badge tone="success">Active</Badge>}
        </div>
        <div className="mt-1 text-xs text-muted">Last sign-in: {fmtDateTime(u.last_login_at)}</div>
      </td>
      <td className="px-4 py-3">
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="icon" onClick={onEdit} aria-label={`Edit ${u.name}`} title="Edit"><Pencil /></Button>
          {u.active && <Button variant="ghost" size="icon" loading={reset.isPending} aria-label={`Reset password for ${u.name}`} title={u.locked ? "Reset password and unlock" : "Reset password"}
            onClick={() => { if (confirm(`Reset ${u.name}'s password? They will be signed out and get a new temporary password.`)) reset.mutate(); }}><KeyRound /></Button>}
          {u.active && !isMe && <Button variant="ghost" size="icon" loading={signOut.isPending} aria-label={`Sign ${u.name} out everywhere`} title="Sign out everywhere"
            onClick={() => { if (confirm(`Sign ${u.name} out on every device now?`)) signOut.mutate(); }}><LogOut /></Button>}
          {u.twofa_enabled && !isMe && <Button variant="ghost" size="icon" loading={reset2fa.isPending} aria-label={`Reset two-step sign-in for ${u.name}`} title="Reset two-step sign-in (lost phone)"
            onClick={() => { if (confirm(`Reset ${u.name}'s two-step sign-in? Do this only if you've checked it's really them (e.g. lost phone). They'll set it up again.`)) reset2fa.mutate(); }}><ShieldOff /></Button>}
          {!u.active && !u.erased && <Button variant="ghost" size="icon" loading={erase.isPending} aria-label={`Remove ${u.name}'s personal data`} title="Remove personal data (former employee)"
            onClick={() => { const id = prompt(`This permanently deletes ${u.name}'s connected accounts, mail and chat copies, calendar copies, notifications and tasks made from their inbox or chats, and replaces their name and email. Timesheets and approvals stay, anonymously.\n\nType ${u.employee_id} to confirm:`); if (id) erase.mutate(id); }}><Eraser className="text-danger" /></Button>}
          {!isMe && !u.erased && <Button variant="ghost" size="icon" loading={toggle.isPending} aria-label={u.active ? `Deactivate ${u.name}` : `Reactivate ${u.name}`} title={u.active ? "Deactivate" : "Reactivate"}
            onClick={() => { if (!u.active || confirm(`Deactivate ${u.name}? They will be signed out and can't sign in until reactivated.`)) toggle.mutate(); }}>
            {u.active ? <UserX className="text-danger" /> : <UserCheck className="text-success" />}
          </Button>}
        </div>
      </td>
    </tr>
  );
}

function EmployeeDialog({ user, options, onClose, onCreated }: { user: User | null; options: Options; onClose: () => void; onCreated: (u: User, pw: string) => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({
    employee_id: user?.employee_id || "", name: user?.name || "", email: user?.email || "", phone: user?.phone || "",
    role: (user?.role || "employee") as Role, department: user?.department || "", designation: user?.designation || "",
    team_lead_id: user?.team_lead_id || "", manager_id: user?.manager_id || "", joined_on: user?.joined_on?.slice(0, 10) || "",
  });
  const [error, setError] = useState("");
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const tls = useMemo(() => options.team_leads.filter((t) => t.id !== user?.id), [options, user]);
  const managers = useMemo(() => options.managers.filter((m) => m.id !== user?.id), [options, user]);
  const tlManager = (id: string) => options.team_leads.find((t) => t.id === id)?.manager_id || "";

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: f.name.trim(), email: f.email.trim(), phone: f.phone.trim() || null, role: f.role,
        department: f.department.trim(), designation: f.designation.trim(),
        team_lead_id: f.role === "employee" ? f.team_lead_id || null : null,
        manager_id: f.role === "employee" || f.role === "team_lead" ? f.manager_id || null : null,
        joined_on: f.joined_on || null,
      };
      if (user) return { updated: await patch<User>(`/users/${user.id}`, body) };
      return { created: await post<{ user: User; temporary_password: string }>("/users", { ...body, employee_id: f.employee_id.trim() }) };
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["users"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); qc.invalidateQueries({ queryKey: ["user-options"] });
      if (r.created) onCreated(r.created.user, r.created.temporary_password);
      else { toast.success("Changes saved."); onClose(); }
    },
    onError: (e) => setError((e as Error).message),
  });

  const submit = (e: FormEvent) => { e.preventDefault(); setError(""); save.mutate(); };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={user ? `Edit ${user.name}` : "Add employee"} description={user ? undefined : "They get a temporary password to sign in once, then choose their own."} className="max-w-xl">
        <form onSubmit={submit} className="space-y-4" noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Employee ID" hint={user ? "Employee IDs can't be changed." : undefined}><Input value={f.employee_id} onChange={set("employee_id")} disabled={!!user} placeholder="EMP1024" /></Field>
            <Field label="Full name"><Input value={f.name} onChange={set("name")} /></Field>
            <Field label="Work email"><Input type="email" value={f.email} onChange={set("email")} /></Field>
            <Field label="Phone (optional)"><Input type="tel" value={f.phone} onChange={set("phone")} /></Field>
            <Field label="Role">
              <Select value={f.role} onChange={set("role")}>{options.roles.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}</Select>
            </Field>
            <Field label="Joined on (optional)"><Input type="date" value={f.joined_on} onChange={set("joined_on")} /></Field>
            <Field label="Department">
              <Input value={f.department} onChange={set("department")} list="departments" placeholder="Engineering" />
            </Field>
            <Field label="Designation"><Input value={f.designation} onChange={set("designation")} placeholder="Software Engineer" /></Field>
            <datalist id="departments">{options.departments.map((d) => <option key={d} value={d} />)}</datalist>
            {f.role === "employee" && (
              <Field label="Team Lead">
                <Select value={f.team_lead_id} onChange={(e) => { const id = e.target.value; setF({ ...f, team_lead_id: id, manager_id: id ? tlManager(id) || f.manager_id : f.manager_id }); }}>
                  <option value="">No team yet</option>
                  {tls.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.employee_id})</option>)}
                </Select>
              </Field>
            )}
            {(f.role === "employee" || f.role === "team_lead") && (
              <Field label="Manager" hint={f.role === "employee" && f.team_lead_id ? "Filled in from the Team Lead's manager." : undefined}>
                <Select value={f.manager_id} onChange={set("manager_id")}>
                  <option value="">No manager</option>
                  {managers.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.employee_id})</option>)}
                </Select>
              </Field>
            )}
          </div>
          {f.role === "employee" && !tls.length && <p className="text-xs text-muted">There are no Team Leads yet. Add one first, or save now and assign a Team Lead later.</p>}
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={save.isPending}>{user ? "Save changes" : "Add employee"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function TempPasswordDialog({ user, password, reason, onClose }: { user: User; password: string; reason: "created" | "reset"; onClose: () => void }) {
  const copy = async () => { try { await navigator.clipboard.writeText(password); toast.success("Copied."); } catch { toast.error("Couldn't copy. Select the text and copy it."); } };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={reason === "created" ? `${user.name} was added` : `New password for ${user.name}`}
        description="Give them this temporary password in person or over a trusted channel. It is shown only once.">
        <div className="space-y-4">
          <div className="rounded-lg border bg-surface-2 p-4">
            <div className="text-xs text-muted">Sign in with {user.employee_id}, {user.email}{user.phone ? ` or ${user.phone}` : ""}</div>
            <div className="mt-2 flex items-center justify-between gap-3">
              <code className="select-all font-mono text-lg tracking-wider">{password}</code>
              <Button variant="outline" size="sm" onClick={copy}><Copy />Copy</Button>
            </div>
          </div>
          <p className="text-sm text-muted">They must choose a new password the first time they sign in. Joined {fmtDate(user.joined_on)}.</p>
          <div className="flex justify-end"><Button onClick={onClose}>Done</Button></div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
