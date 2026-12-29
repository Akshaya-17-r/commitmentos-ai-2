import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  AlertTriangle, CalendarCheck, PartyPopper, TreePalm, CalendarClock, ListTodo, MailCheck, MailWarning, CheckCircle2, Clock, History, Lock, Mail, Phone, ShieldCheck, Sparkles,
  UserCheck, UserMinus, UserPlus, Users, UsersRound, type LucideIcon,
} from "lucide-react";
import { get } from "@/lib/api";
import type { AuditEntry, Contact, Role, Sprint, Task, TaskCounts, User } from "@/lib/types";
import { TaskRow } from "@/components/tasks";
import { SprintCard } from "./Jira";
import { dayLabel, fmtDate, fmtDateTime, timeLabel } from "@/lib/utils";
import { WeeklySummaryCard } from "@/components/Extras";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Empty, RoleBadge, Spinner, Stat } from "@/components/ui";

type Count = { name: string; count: number };
interface MyTasks extends TaskCounts { next: Task[]; today: string; gmail: { connected: boolean; email: string | null; last_sync_at: string | null; last_error: string | null } }
interface Away { name: string; type_label: string; start_date: string; end_date: string; half_day: boolean; today: boolean }
interface Base {
  role: Role; role_label: string; me: User; capabilities: string[]; my_tasks: MyTasks;
  holidays_next: { date: string; name: string; optional: boolean }[];
  my_leave: { id: string; type_label: string; start_date: string; end_date: string; days: number; status: string }[];
  away: Away[]; pending_approvals: number;
  assigned_to_me: { open: number; overdue: number };
  sprints?: Sprint[];
  projects: { id: string; name: string; key: string; health: { level: "green" | "amber" | "red"; progress: number; flags: { level: string; text: string }[] }; end_date: string | null; next_milestone: { name: string; due_date: string } | null }[];
  meetings_next: { id: string; title: string; date: string; start: string; end: string; meet: string | null }[];
  delegation?: { open: number; overdue: number; blocked: number; quiet: number; overloaded: { name: string; open: number; overdue: number }[] };
}
type Load = TaskCounts & { id: string; name: string; gmail_connected: boolean };
type TeamLoad = { team_lead: string; open: number; overdue: number; due_week: number; done_7d: number };
interface EmpDash extends Base { team_lead: Contact | null; manager: Contact | null; teammates: User[] }
interface TlDash extends Base { manager: Contact | null; stats: Record<string, number>; team: User[]; by_designation: Count[]; workload: Load[] }
interface MgrDash extends Base { stats: Record<string, number>; teams: { team_lead: Contact; members: number }[]; unassigned: User[]; by_department: Count[]; team_workload: TeamLoad[] }
interface HrDash extends Base { stats: Record<string, number>; by_role: (Count & { role: Role })[]; by_department: Count[]; recent_activity: AuditEntry[] }

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };

export default function DashboardPage() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => get<Base>("/dashboard") });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <Card className="p-6 text-sm text-danger">Couldn't load your dashboard: {(q.error as Error)?.message}</Card>;
  const d = q.data;
  return (
    <div className="space-y-6">
      <Hero d={d} />
      {d.pending_approvals > 0 && (
        <Card className="flex flex-wrap items-center justify-between gap-3 border-warning/40 bg-warning-soft/50 px-5 py-3">
          <div className="flex items-center gap-2 text-sm"><TreePalm className="size-4 text-warning" />{d.pending_approvals} leave {d.pending_approvals === 1 ? "request is" : "requests are"} waiting for your approval.</div>
          <Link to="/leave"><Button size="sm">Review</Button></Link>
        </Card>
      )}
      {d.projects.length > 0 && (
        <Card>
          <CardHeader title="My projects" icon={ListTodo} action={<Link to="/projects"><Button variant="outline" size="sm">All projects</Button></Link>} />
          <ul className="divide-y">{d.projects.map((p) => (
            <li key={p.id}><Link to={`/projects/${p.id}`} className="flex items-center gap-4 px-5 py-3 text-sm hover:bg-surface-2">
              <div className="min-w-0 flex-1"><div className="font-medium">{p.name} <span className="font-normal text-muted">· {p.key}</span></div>
                <div className="text-xs text-muted">{p.next_milestone ? `Next: ${p.next_milestone.name}, ${dayLabel(p.next_milestone.due_date)}` : p.end_date ? `Ends ${dayLabel(p.end_date)}` : ""}{p.health.flags.find((f) => f.level !== "info") ? ` · ${p.health.flags.find((f) => f.level !== "info")!.text}` : ""}</div></div>
              <div className="w-32"><div className="h-2 rounded-full bg-surface-2"><div className={`h-2 rounded-full ${p.health.level === "red" ? "bg-danger" : p.health.level === "amber" ? "bg-warning" : "bg-success"}`} style={{ width: `${p.health.progress}%` }} /></div></div>
              <span className="w-10 text-right text-xs tabular-nums text-muted">{p.health.progress}%</span>
            </Link></li>))}</ul>
        </Card>
      )}
      {d.delegation && <DelegationPanel x={d.delegation} />}
      {d.sprints?.[0] && <SprintCard sp={d.sprints[0]} compact />}
      <MyTasksPanel t={d.my_tasks} assigned={d.assigned_to_me} />
      <WeeklySummaryCard />
      {d.meetings_next.length > 0 && (
        <Card>
          <CardHeader title="Next meetings" icon={CalendarClock} action={<Link to="/meetings"><Button variant="outline" size="sm">Meetings</Button></Link>} />
          <ul className="divide-y">{d.meetings_next.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-5 py-2.5 text-sm"><div className="w-36 shrink-0 text-muted">{dayLabel(m.date)}, {timeLabel(m.start)}</div><div className="flex-1 font-medium">{m.title}</div>
              {m.meet && <a href={m.meet} target="_blank" rel="noreferrer" className="text-xs text-primary hover:underline">Join Meet</a>}</li>))}</ul>
        </Card>
      )}
      <TimeOffPanel d={d} />
      {d.role === "employee" && <EmployeeView d={d as EmpDash} />}
      {d.role === "team_lead" && <TeamLeadView d={d as TlDash} />}
      {d.role === "manager" && <ManagerView d={d as MgrDash} />}
      {d.role === "hr" && <HrView d={d as HrDash} />}
      <ComingNext />
    </div>
  );
}

function Hero({ d }: { d: Base }) {
  return (
    <Card className={`role-${d.role} overflow-hidden`}>
      <div className="flex flex-wrap items-start justify-between gap-4 p-5 sm:p-6" style={{ background: "linear-gradient(120deg, color-mix(in oklch, var(--role) 12%, transparent), transparent 60%)" }}>
        <div>
          <div className="text-sm text-muted">{greeting()},</div>
          <h1 className="mt-0.5 text-2xl font-semibold tracking-tight">{d.me.name}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
            <RoleBadge role={d.role} label={`${d.role_label} dashboard`} />
            <span>{d.me.employee_id}</span>
            {d.me.designation && <span>· {d.me.designation}</span>}
          </div>
        </div>
        <div className="text-right text-xs text-muted">
          <div className="flex items-center justify-end gap-1"><Clock className="size-3.5" />Last sign-in</div>
          <div className="mt-0.5 text-sm text-fg">{fmtDateTime(d.me.last_login_at)}</div>
        </div>
      </div>
      <details className="group border-t px-5 py-2.5 sm:px-6">
        <summary className="cursor-pointer list-none text-xs font-medium text-muted hover:text-fg [&::-webkit-details-marker]:hidden">
          What you can do here <span className="inline-block transition-transform group-open:rotate-90">›</span>
        </summary>
        <ul className="mt-2 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          {d.capabilities.map((c) => <li key={c} className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0" style={{ color: "var(--role)" }} />{c}</li>)}
        </ul>
      </details>
    </Card>
  );
}

function ContactCard({ title, c, empty }: { title: string; c: Contact | null; empty: string }) {
  return (
    <Card>
      <CardHeader title={title} />
      <CardBody>
        {c ? (
          <div className="flex items-start gap-3">
            <Avatar name={c.name} className="size-10" />
            <div className="min-w-0 space-y-1 text-sm">
              <div className="font-medium">{c.name} <span className="font-normal text-muted">· {c.employee_id}</span></div>
              <div className="text-muted">{c.designation || c.role_label}</div>
              <a href={`mailto:${c.email}`} className="flex items-center gap-1.5 text-primary hover:underline"><Mail className="size-3.5" />{c.email}</a>
              {c.phone && <a href={`tel:${c.phone}`} className="flex items-center gap-1.5 text-primary hover:underline"><Phone className="size-3.5" />{c.phone}</a>}
            </div>
          </div>
        ) : <p className="text-sm text-muted">{empty}</p>}
      </CardBody>
    </Card>
  );
}

function PeopleList({ people, empty, icon = Users, meta }: { people: User[]; empty: string; icon?: LucideIcon; meta?: (u: User) => React.ReactNode }) {
  if (!people.length) return <Empty icon={icon} title={empty} />;
  return (
    <ul className="divide-y">
      {people.map((u) => (
        <li key={u.id} className="flex items-center gap-3 px-5 py-3">
          <Avatar name={u.name} />
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium">{u.name} <span className="font-normal text-muted">· {u.employee_id}</span></div>
            <div className="truncate text-xs text-muted">{u.designation || u.role_label}{u.department ? ` · ${u.department}` : ""}</div>
          </div>
          {meta?.(u)}
          <a href={`mailto:${u.email}`} className="rounded-md p-1.5 text-muted hover:bg-surface-2 hover:text-primary" aria-label={`Email ${u.name}`}><Mail className="size-4" /></a>
        </li>
      ))}
    </ul>
  );
}

function CountChart({ data, color = "var(--color-primary)" }: { data: Count[]; color?: string }) {
  if (!data.length) return <Empty icon={UsersRound} title="No people yet" />;
  const rows = data.slice(0, 8);
  return (
    <div style={{ height: Math.max(140, rows.length * 38) }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 24, top: 4, bottom: 4 }}>
          <XAxis type="number" allowDecimals={false} hide />
          <YAxis type="category" dataKey="name" width={130} tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: "var(--color-muted)" }} />
          <Tooltip cursor={{ fill: "var(--color-surface-2)" }} contentStyle={{ background: "var(--color-surface)", border: "1px solid var(--color-border)", borderRadius: 8, fontSize: 12 }} formatter={(v) => [v, "People"]} />
          <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={18} label={{ position: "right", fontSize: 12, fill: "var(--color-fg)" }}>
            {rows.map((r) => <Cell key={r.name} fill={color} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/* Employee */
function EmployeeView({ d }: { d: EmpDash }) {
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-6">
        <ContactCard title="Your Team Lead" c={d.team_lead} empty="You haven't been placed in a team yet. HR can assign your Team Lead." />
        <ContactCard title="Your Manager" c={d.manager} empty="No manager is assigned yet." />
      </div>
      <Card className="lg:col-span-2">
        <CardHeader title="Your teammates" description={d.team_lead ? `People in ${d.team_lead.name.split(" ")[0]}'s team` : undefined} icon={Users}
          action={<Link to="/team"><Button variant="outline" size="sm">Open team</Button></Link>} />
        <PeopleList people={d.teammates} empty={d.team_lead ? "You're the only one in this team so far" : "No team yet"} />
      </Card>
    </div>
  );
}

/* Team Lead */
function TeamLeadView({ d }: { d: TlDash }) {
  const active = d.team.filter((u) => u.active);
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Team size" value={d.stats.team_size} icon={Users} />
        <Stat label="New in last 30 days" value={d.stats.new_joiners} icon={UserPlus} tone="success" />
        <Stat label="Not signed in yet" value={d.stats.not_signed_in} icon={AlertTriangle} tone={d.stats.not_signed_in ? "warning" : "neutral"} />
        <Stat label="Inactive" value={d.stats.inactive} icon={UserMinus} tone="neutral" />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Your team" description="Everyone who reports to you" icon={UsersRound} />
          <PeopleList people={active} empty="No one reports to you yet. HR adds people to your team."
            meta={(u) => !u.last_login_at ? <Badge tone="warning">Not signed in</Badge> : <span className="hidden text-xs text-muted sm:block">Seen {fmtDate(u.last_login_at)}</span>} />
        </Card>
        <div className="space-y-6">
          <ContactCard title="You report to" c={d.manager} empty="No manager is assigned yet." />
          <Card><CardHeader title="Roles in your team" /><CardBody><CountChart data={d.by_designation} color="oklch(0.56 0.14 155)" /></CardBody></Card>
        </div>
      </div>
      <WorkloadTable rows={d.workload} />
    </>
  );
}

/* Manager */
function ManagerView({ d }: { d: MgrDash }) {
  const teamData = d.teams.map((t) => ({ name: t.team_lead.name, count: t.members }));
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Headcount" value={d.stats.headcount} icon={Users} hint={`${d.stats.employees} employees`} />
        <Stat label="Team Leads" value={d.stats.team_leads} icon={UserCheck} tone="info" />
        <Stat label="New in last 30 days" value={d.stats.new_joiners} icon={UserPlus} tone="success" />
        <Stat label="Without a Team Lead" value={d.stats.unassigned} icon={AlertTriangle} tone={d.stats.unassigned ? "warning" : "neutral"} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Your teams" description="Members under each Team Lead" icon={UsersRound} />
          <CardBody>{d.teams.length ? <CountChart data={teamData} color="oklch(0.6 0.15 60)" /> : <Empty icon={UsersRound} title="No Team Leads report to you yet" />}</CardBody>
        </Card>
        <Card>
          <CardHeader title="By department" />
          <CardBody><CountChart data={d.by_department} /></CardBody>
        </Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Team Leads" icon={UserCheck} />
          {d.teams.length ? (
            <ul className="divide-y">
              {d.teams.map((t) => (
                <li key={t.team_lead.id} className="flex items-center gap-3 px-5 py-3">
                  <Avatar name={t.team_lead.name} />
                  <div className="min-w-0 flex-1"><div className="truncate text-sm font-medium">{t.team_lead.name}</div><div className="truncate text-xs text-muted">{t.team_lead.email}</div></div>
                  <Badge tone="primary">{t.members} {t.members === 1 ? "member" : "members"}</Badge>
                </li>
              ))}
            </ul>
          ) : <Empty icon={UserCheck} title="No Team Leads yet" />}
        </Card>
        <Card>
          <CardHeader title="Needs a Team Lead" description="Your direct reports with no team" icon={AlertTriangle} />
          <PeopleList people={d.unassigned} empty="Everyone is in a team" icon={CheckCircle2} />
        </Card>
      </div>
      <Card>
        <CardHeader title="Work per team" description="Open tasks across each team, from email and added by hand. Counts only; task details stay private." icon={ListTodo} />
        {d.team_workload.length ? (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead className="bg-surface-2 text-left text-xs text-muted"><tr><th className="px-5 py-2 font-medium">Team</th><th className="px-3 py-2 text-right font-medium">Open</th><th className="px-3 py-2 text-right font-medium">Overdue</th><th className="px-3 py-2 text-right font-medium">Due in 7 days</th><th className="px-5 py-2 text-right font-medium">Done last 7 days</th></tr></thead>
            <tbody className="divide-y">{d.team_workload.map((w) => (
              <tr key={w.team_lead}><td className="px-5 py-2.5">{w.team_lead}</td><td className="px-3 text-right tabular-nums">{w.open}</td>
                <td className={`px-3 text-right tabular-nums ${w.overdue ? "font-medium text-danger" : ""}`}>{w.overdue}</td><td className="px-3 text-right tabular-nums">{w.due_week}</td><td className="px-5 text-right tabular-nums text-success">{w.done_7d}</td></tr>))}</tbody>
          </table></div>
        ) : <Empty icon={ListTodo} title="No teams yet" />}
      </Card>
    </>
  );
}

/* HR */
const ROLE_COLOR: Record<Role, string> = { employee: "oklch(0.55 0.13 240)", team_lead: "oklch(0.56 0.14 155)", manager: "oklch(0.6 0.15 60)", hr: "oklch(0.55 0.18 330)" };

function HrView({ d }: { d: HrDash }) {
  const s = d.stats;
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Active employees" value={s.active} icon={Users} hint={`${s.total} accounts in all`} />
        <Stat label="New in last 30 days" value={s.new_joiners} icon={UserPlus} tone="success" />
        <Stat label="Haven't signed in yet" value={s.pending_first_login} icon={CalendarClock} tone={s.pending_first_login ? "warning" : "neutral"} hint="Still on a temporary password" />
        <Stat label="Locked accounts" value={s.locked} icon={Lock} tone={s.locked ? "danger" : "neutral"} hint={`${s.gmail_connected} of ${s.active} have connected Gmail`} />
      </div>
      {s.employees_without_team_lead > 0 && (
        <Card className="flex flex-wrap items-center justify-between gap-3 border-warning/40 bg-warning-soft/50 px-5 py-3">
          <div className="flex items-center gap-2 text-sm"><AlertTriangle className="size-4 text-warning" />{s.employees_without_team_lead} {s.employees_without_team_lead === 1 ? "employee has" : "employees have"} no Team Lead.</div>
          <Link to="/employees?role=employee"><Button variant="outline" size="sm">Review employees</Button></Link>
        </Card>
      )}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader title="People by role" />
          <CardBody className="space-y-3">
            {d.by_role.map((r) => {
              const pct = s.active ? Math.round((r.count / s.active) * 100) : 0;
              return (
                <div key={r.role}>
                  <div className="mb-1 flex justify-between text-sm"><span>{r.name}</span><span className="tabular-nums text-muted">{r.count}</span></div>
                  <div className="h-2 rounded-full bg-surface-2"><div className="h-2 rounded-full" style={{ width: `${pct}%`, background: ROLE_COLOR[r.role] }} /></div>
                </div>
              );
            })}
          </CardBody>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="People by department" />
          <CardBody><CountChart data={d.by_department} color="oklch(0.55 0.18 330)" /></CardBody>
        </Card>
      </div>
      <Card>
        <CardHeader title="Recent account activity" description="Sign-ins and changes, newest first" icon={History}
          action={<Link to="/activity"><Button variant="outline" size="sm">See all</Button></Link>} />
        <ActivityList items={d.recent_activity} />
      </Card>
    </>
  );
}

export function ActivityList({ items }: { items: AuditEntry[] }) {
  if (!items.length) return <Empty icon={History} title="No activity yet" />;
  const tone = (a: string) => (a === "login_failed" || a === "account_locked" || a === "user_deactivated" ? "danger" : a === "login" || a === "logout" ? "neutral" : "primary");
  return (
    <ul className="divide-y">
      {items.map((e, i) => (
        <li key={i} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5 text-sm">
          <Badge tone={tone(e.action)}>{e.label}</Badge>
          <span className="min-w-0 flex-1 truncate">
            {e.actor_name || "Someone"}
            {e.target_name && e.target_name !== e.actor_name ? <span className="text-muted"> → {e.target_name}</span> : null}
            {e.detail ? <span className="text-muted"> · {e.detail}</span> : null}
          </span>
          <span className="text-xs text-muted">{fmtDateTime(e.at)}</span>
        </li>
      ))}
    </ul>
  );
}

function ComingNext() {
  return (
    <Card className="flex flex-wrap items-center gap-3 border-dashed px-5 py-4 text-sm text-muted">
      <Sparkles className="size-4 text-primary" />
      <span>Tasks from email, Google Calendar, leave and holidays are all on your Calendar page.</span>
      <ShieldCheck className="ml-auto hidden size-4 sm:block" />
    </Card>
  );
}

function MyTasksPanel({ t, assigned }: { t: MyTasks; assigned: { open: number; overdue: number } }) {
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader title="Your next tasks" description={assigned.open ? `${assigned.open} assigned to you by your lead${assigned.overdue ? `, ${assigned.overdue} overdue` : ""}` : "From your work email, your lead and the ones you added"} icon={CalendarCheck}
          action={<Link to="/tasks"><Button variant="outline" size="sm">Open calendar</Button></Link>} />
        <div className="grid grid-cols-4 divide-x border-b text-center">
          {([["Overdue", t.overdue, "text-danger"], ["Today", t.due_today, ""], ["Next 7 days", t.due_week, ""], ["Open", t.open, ""]] as const).map(([l, v, c]) => (
            <div key={l} className="py-3"><div className={`text-xl font-semibold tabular-nums ${v ? c : ""}`}>{v}</div><div className="text-xs text-muted">{l}</div></div>))}
        </div>
        {t.next.length ? <ul className="divide-y">{t.next.map((x) => <TaskRow key={x.id} t={x} today={t.today} compact />)}</ul>
          : <Empty icon={CalendarCheck} title="Nothing with a due date" text={t.gmail.connected ? "New tasks from your email will appear here." : undefined} />}
      </Card>
      <Card>
        <CardHeader title="Work email" icon={t.gmail.connected ? MailCheck : MailWarning} />
        <CardBody className="space-y-3 text-sm">
          {t.gmail.connected ? (<>
            <div><div className="font-medium">{t.gmail.email}</div><div className="text-muted">Last checked {fmtDateTime(t.gmail.last_sync_at)}</div></div>
            {t.gmail.last_error && <p className="rounded-lg bg-danger-soft px-3 py-2 text-danger">{t.gmail.last_error}</p>}
            <Link to="/email"><Button variant="outline" size="sm">See analysed email</Button></Link>
          </>) : (<>
            <p className="text-muted">Connect Gmail and the AI turns requests, meetings and deadlines in your work email into tasks on your calendar.</p>
            <Link to="/email"><Button size="sm">Connect Gmail</Button></Link>
          </>)}
          <p className="text-xs text-muted">Done in the last 7 days: <b className="text-fg">{t.done_7d}</b></p>
        </CardBody>
      </Card>
    </div>
  );
}

function WorkloadTable({ rows }: { rows: Load[] }) {
  return (
    <Card>
      <CardHeader title="Team workload" description="How many tasks each person has. Task details stay private to them." icon={ListTodo} />
      {rows.length ? (
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead className="bg-surface-2 text-left text-xs text-muted"><tr><th className="px-5 py-2 font-medium">Person</th><th className="px-3 py-2 text-right font-medium">Open</th><th className="px-3 py-2 text-right font-medium">Overdue</th><th className="px-3 py-2 text-right font-medium">Due today</th><th className="px-3 py-2 text-right font-medium">Due in 7 days</th><th className="px-3 py-2 text-right font-medium">Done last 7 days</th><th className="px-5 py-2 font-medium">Gmail</th></tr></thead>
          <tbody className="divide-y">{rows.map((w) => (
            <tr key={w.id}><td className="px-5 py-2.5"><div className="flex items-center gap-2"><Avatar name={w.name} className="size-7" />{w.name}</div></td>
              <td className="px-3 text-right tabular-nums">{w.open}</td><td className={`px-3 text-right tabular-nums ${w.overdue ? "font-medium text-danger" : ""}`}>{w.overdue}</td>
              <td className="px-3 text-right tabular-nums">{w.due_today}</td><td className="px-3 text-right tabular-nums">{w.due_week}</td><td className="px-3 text-right tabular-nums text-success">{w.done_7d}</td>
              <td className="px-5">{w.gmail_connected ? <Badge tone="success">Connected</Badge> : <Badge>Not connected</Badge>}</td></tr>))}</tbody>
        </table></div>
      ) : <Empty icon={ListTodo} title="No one in your team yet" />}
    </Card>
  );
}

function TimeOffPanel({ d }: { d: Base }) {
  const range = (s: string, e: string) => (s === e ? dayLabel(s) : `${dayLabel(s)} – ${dayLabel(e)}`);
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card>
        <CardHeader title="Who's away" description="Next 7 days" icon={TreePalm} action={<Link to="/calendar"><Button variant="outline" size="sm">Calendar</Button></Link>} />
        {d.away.length ? <ul className="divide-y">{d.away.map((a, i) => (
          <li key={i} className="flex items-center gap-3 px-5 py-2.5 text-sm"><Avatar name={a.name} className="size-7" />
            <div className="min-w-0 flex-1"><div className="truncate font-medium">{a.name}</div><div className="text-xs text-muted">{a.type_label} · {range(a.start_date, a.end_date)}</div></div>
            {a.today && <Badge tone="info">Today</Badge>}</li>))}</ul>
          : <Empty icon={TreePalm} title="Everyone's in" />}
      </Card>
      <Card>
        <CardHeader title="My leave" icon={TreePalm} action={<Link to="/leave"><Button variant="outline" size="sm">Apply</Button></Link>} />
        {d.my_leave.length ? <ul className="divide-y">{d.my_leave.map((l) => (
          <li key={l.id} className="flex items-center gap-3 px-5 py-2.5 text-sm"><div className="min-w-0 flex-1"><div className="font-medium">{l.type_label}</div><div className="text-xs text-muted">{range(l.start_date, l.end_date)} · {l.days} day{l.days === 1 ? "" : "s"}</div></div>
            <Badge tone={l.status === "approved" ? "success" : "warning"}>{l.status === "approved" ? "Approved" : "Pending"}</Badge></li>))}</ul>
          : <Empty icon={TreePalm} title="No upcoming leave" />}
      </Card>
      <Card>
        <CardHeader title="Next holidays" icon={PartyPopper} action={<Link to="/holidays"><Button variant="outline" size="sm">All</Button></Link>} />
        {d.holidays_next.length ? <ul className="divide-y">{d.holidays_next.map((h) => (
          <li key={h.date} className="flex items-center gap-3 px-5 py-2.5 text-sm"><div className="w-24 shrink-0 text-muted">{dayLabel(h.date)}</div><div className="flex-1">{h.name}</div>{h.optional && <Badge>Optional</Badge>}</li>))}</ul>
          : <Empty icon={PartyPopper} title="None in the next 60 days" />}
      </Card>
    </div>
  );
}

function DelegationPanel({ x }: { x: NonNullable<Base["delegation"]> }) {
  return (
    <Card>
      <CardHeader title="Work you've assigned" icon={ListTodo} action={<Link to="/delegate"><Button variant="outline" size="sm">Open Delegate</Button></Link>} />
      <div className="grid grid-cols-4 divide-x border-b text-center">
        {([["Open", x.open, ""], ["Overdue", x.overdue, "text-danger"], ["Blocked", x.blocked, "text-warning"], ["Quiet 3+ days", x.quiet, ""]] as const).map(([l, v, c]) => (
          <div key={l} className="py-3"><div className={`text-xl font-semibold tabular-nums ${v ? c : ""}`}>{v}</div><div className="text-xs text-muted">{l}</div></div>))}
      </div>
      {x.overloaded.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 px-5 py-3 text-sm"><AlertTriangle className="size-4 text-warning" />Looks overloaded:
          {x.overloaded.map((o) => <Badge key={o.name} tone="warning">{o.name} · {o.open} open{o.overdue ? `, ${o.overdue} overdue` : ""}</Badge>)}</div>
      ) : <div className="px-5 py-3 text-sm text-muted">No one in your team looks overloaded.</div>}
    </Card>
  );
}
