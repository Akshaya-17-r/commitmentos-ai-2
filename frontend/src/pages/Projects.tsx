import { useMemo, useState, type DragEvent, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, ExternalLink, Flag, FolderKanban, GanttChart, HeartPulse, Plus, Settings, Sparkles, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, get, patch, post } from "@/lib/api";
import type { User } from "@/lib/types";
import { cn, dayLabel, fmtDate, fmtDateTime } from "@/lib/utils";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Dialog, DialogContent, Empty, ErrorText, Field, Input, PageHeader, Select, Spinner, type Tone } from "@/components/ui";

type Level = "green" | "amber" | "red";
interface Health { level: Level; flags: { level: string; text: string }[]; progress: number; total: number; done: number; overdue: number; blocked: number }
interface PSummary {
  id: string; name: string; key: string; description: string | null; status: string; owner_id: string; owner_name: string; member_ids: string[];
  members: { id: string; name: string }[]; start_date: string | null; end_date: string | null; jira_project_key: string | null; health: Health;
  next_milestone: { name: string; due_date: string } | null; can_manage: boolean; is_member: boolean;
}
type Col = "todo" | "in_progress" | "review" | "done";
interface PTask { id: string; title: string; details: string; status: string; priority: string; due_date: string | null; overdue: boolean; assignee_id: string | null; assignee_name: string | null; column: Col; milestone_id: string | null }
interface Milestone { id: string; name: string; due_date: string; done: boolean; tasks: number; tasks_done: number }
interface JiraCard { key: string; summary: string; status: string; column: Col; assignee_name: string | null; due_date: string | null; url: string | null; points: number | null }
interface Report { at: string; by: string; headline: string; status: string; done: string[]; next: string[]; risks: string[]; asks: string[] }
interface PFull extends PSummary { tasks: PTask[]; milestones: Milestone[]; jira_issues: JiraCard[]; reports: Report[] }

const LEVEL: Record<Level, [string, Tone]> = { green: ["On track", "success"], amber: ["Needs attention", "warning"], red: ["At risk", "danger"] };
const COLS: [Col, string][] = [["todo", "To do"], ["in_progress", "In progress"], ["review", "Review"], ["done", "Done"]];

function Progress({ value, level }: { value: number; level: Level }) {
  return <div className="h-2 w-full rounded-full bg-surface-2"><div className={cn("h-2 rounded-full", level === "red" ? "bg-danger" : level === "amber" ? "bg-warning" : "bg-success")} style={{ width: `${value}%` }} /></div>;
}

export default function ProjectsPage() {
  const q = useQuery({ queryKey: ["projects"], queryFn: () => get<{ items: PSummary[]; can_create: boolean }>("/projects") });
  const [creating, setCreating] = useState(false);
  return (
    <div>
      <PageHeader title="Projects" description="Plan work with your team: a board, milestones, a timeline, linked Jira issues and a health check."
        action={q.data?.can_create ? <Button onClick={() => setCreating(true)}><Plus />New project</Button> : undefined} />
      {q.isLoading ? <Spinner /> : !q.data?.items.length ? <Card><Empty icon={FolderKanban} title="No projects yet" text={q.data?.can_create ? "Create one and add your team." : "You'll see projects you're added to here."} /></Card> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {q.data.items.map((p) => (
            <Link key={p.id} to={`/projects/${p.id}`}>
              <Card className="h-full p-5 transition-shadow hover:shadow-md">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0"><div className="text-xs font-medium text-muted">{p.key}</div><div className="truncate text-lg font-semibold">{p.name}</div></div>
                  <Badge tone={LEVEL[p.health.level][1]}>{LEVEL[p.health.level][0]}</Badge>
                </div>
                <div className="mt-3 flex items-center gap-2"><Progress value={p.health.progress} level={p.health.level} /><span className="text-xs tabular-nums text-muted">{p.health.progress}%</span></div>
                <div className="mt-3 space-y-1 text-xs text-muted">
                  <div>{p.health.done}/{p.health.total} done{p.health.overdue ? ` · ${p.health.overdue} overdue` : ""}{p.end_date ? ` · ends ${fmtDate(p.end_date)}` : ""}</div>
                  {p.next_milestone && <div className="flex items-center gap-1"><Flag className="size-3" />{p.next_milestone.name} · {dayLabel(p.next_milestone.due_date)}</div>}
                  {p.health.flags.filter((f) => f.level !== "info")[0] && <div className="flex items-center gap-1 text-danger"><AlertTriangle className="size-3" />{p.health.flags.filter((f) => f.level !== "info")[0].text}</div>}
                </div>
                <div className="mt-3 flex -space-x-2">{[{ id: p.owner_id, name: p.owner_name }, ...p.members].slice(0, 6).map((m) => <Avatar key={m.id} name={m.name} className="size-7 ring-2 ring-surface" />)}</div>
              </Card>
            </Link>
          ))}
        </div>
      )}
      {creating && <ProjectDialog onClose={() => setCreating(false)} />}
    </div>
  );
}

function PeoplePicker({ value, onChange, exclude }: { value: string[]; onChange: (v: string[]) => void; exclude?: string }) {
  const dir = useQuery({ queryKey: ["people", ""], queryFn: () => get<{ items: User[] }>("/people") });
  const list = (dir.data?.items || []).filter((u) => u.id !== exclude);
  return (
    <div className="max-h-48 space-y-1 overflow-y-auto rounded-lg border p-2">
      {list.map((u) => (
        <label key={u.id} className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-surface-2">
          <input type="checkbox" checked={value.includes(u.id)} onChange={(e) => onChange(e.target.checked ? [...value, u.id] : value.filter((x) => x !== u.id))} className="accent-[var(--color-primary)]" />
          <Avatar name={u.name} className="size-6" />{u.name}<span className="text-xs text-muted">{u.designation}</span>
        </label>
      ))}
    </div>
  );
}

function ProjectDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [f, setF] = useState({ name: "", key: "", description: "", start_date: "", end_date: "", jira_project_key: "" });
  const [members, setMembers] = useState<string[]>([]);
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () => post<PSummary>("/projects", { ...f, start_date: f.start_date || null, end_date: f.end_date || null, member_ids: members }),
    onSuccess: (p) => { qc.invalidateQueries({ queryKey: ["projects"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); toast.success("Project created. Members were told."); nav(`/projects/${p.id}`); },
    onError: (e) => setError((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="New project" className="max-w-xl">
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); setError(""); save.mutate(); }} className="space-y-4" noValidate>
          <div className="grid grid-cols-3 gap-3"><Field label="Name" className="col-span-2"><Input value={f.name} onChange={set("name")} placeholder="Refunds v2" /></Field><Field label="Short key"><Input value={f.key} onChange={set("key")} placeholder="Auto" maxLength={10} /></Field></div>
          <Field label="What it's about (optional)"><Input value={f.description} onChange={set("description")} maxLength={1000} /></Field>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Start"><Input type="date" value={f.start_date} onChange={set("start_date")} /></Field>
            <Field label="End"><Input type="date" value={f.end_date} onChange={set("end_date")} /></Field>
            <Field label="Jira project key" hint="Optional, e.g. COM"><Input value={f.jira_project_key} onChange={set("jira_project_key")} /></Field>
          </div>
          <div><div className="mb-1.5 text-sm font-medium">Members</div><PeoplePicker value={members} onChange={setMembers} /></div>
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button type="submit" loading={save.isPending}>Create project</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ProjectPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["project", id], queryFn: () => get<PFull>(`/projects/${id}`) });
  const [tab, setTab] = useState<"board" | "timeline" | "health" | "settings">("board");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["project", id] }); qc.invalidateQueries({ queryKey: ["projects"] }); qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };
  if (q.isLoading) return <Spinner />;
  if (!q.data) return <Card className="p-5 text-sm text-danger">{(q.error as Error)?.message}</Card>;
  const p = q.data;
  return (
    <div>
      <Link to="/projects" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:text-fg"><ArrowLeft className="size-4" />Projects</Link>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-xs font-medium text-muted">{p.key} · owner {p.owner_name}{p.jira_project_key ? ` · Jira ${p.jira_project_key}` : ""}</div>
          <h1 className="text-2xl font-semibold tracking-tight">{p.name}</h1>
          {p.description && <p className="mt-1 max-w-2xl text-sm text-muted">{p.description}</p>}
        </div>
        <div className="w-64"><div className="mb-1 flex justify-between text-xs"><Badge tone={LEVEL[p.health.level][1]}>{LEVEL[p.health.level][0]}</Badge><span className="tabular-nums text-muted">{p.health.done}/{p.health.total} · {p.health.progress}%</span></div><Progress value={p.health.progress} level={p.health.level} /></div>
      </div>
      <div className="mb-4 flex flex-wrap gap-1 rounded-lg border bg-surface p-1" role="tablist">
        {([["board", "Board", FolderKanban], ["timeline", "Milestones & timeline", GanttChart], ["health", "Health & report", HeartPulse], ...(p.can_manage ? [["settings", "Settings", Settings]] : [])] as [typeof tab, string, typeof Settings][]).map(([k, l, I]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}><I className="size-4" />{l}</button>
        ))}
      </div>
      {tab === "board" && <Board p={p} onChange={refresh} />}
      {tab === "timeline" && <Timeline p={p} onChange={refresh} />}
      {tab === "health" && <HealthTab p={p} onChange={refresh} />}
      {tab === "settings" && <SettingsTab p={p} onChange={refresh} />}
    </div>
  );
}

function Board({ p, onChange }: { p: PFull; onChange: () => void }) {
  const [adding, setAdding] = useState<Col | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const canEdit = p.can_manage || p.is_member;
  const move = useMutation({ mutationFn: ({ id, col }: { id: string; col: Col }) => patch(`/projects/${p.id}/tasks/${id}`, { column: col }), onSuccess: onChange, onError: (e) => toast.error((e as Error).message) });
  const people = [{ id: p.owner_id, name: p.owner_name }, ...p.members];
  const ms = Object.fromEntries(p.milestones.map((m) => [m.id, m.name]));
  return (
    <>
      <div className="grid gap-4 lg:grid-cols-4">
        {COLS.map(([col, label]) => {
          const cards = p.tasks.filter((t) => t.column === col);
          const jcards = p.jira_issues.filter((j) => j.column === col);
          return (
            <div key={col} onDragOver={(e: DragEvent) => canEdit && e.preventDefault()} onDrop={() => { if (drag) move.mutate({ id: drag, col }); setDrag(null); }}
              className="flex min-h-64 flex-col rounded-xl border bg-surface-2/60 p-2">
              <div className="flex items-center justify-between px-2 py-1.5"><span className="text-sm font-semibold">{label} <span className="font-normal text-muted">{cards.length + jcards.length}</span></span>
                {canEdit && <button onClick={() => setAdding(col)} className="rounded p-1 text-muted hover:bg-surface hover:text-fg" aria-label={`Add a task to ${label}`}><Plus className="size-4" /></button>}</div>
              <div className="flex-1 space-y-2">
                {cards.map((t) => (
                  <div key={t.id} draggable={canEdit} onDragStart={() => setDrag(t.id)} className={cn("rounded-lg border bg-surface p-3 text-sm shadow-sm", canEdit && "cursor-grab")}>
                    <div className={cn("font-medium", t.status === "done" && "text-muted line-through")}>{t.title}</div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                      {t.assignee_name ? <span className="inline-flex items-center gap-1"><Avatar name={t.assignee_name} className="size-5 text-[9px]" />{t.assignee_name.split(" ")[0]}</span> : <Badge tone="warning">No one</Badge>}
                      {t.due_date && <span className={cn(t.overdue && "font-medium text-danger")}>{dayLabel(t.due_date)}</span>}
                      {t.priority === "high" && t.status !== "done" && <Badge tone="danger">High</Badge>}
                      {t.status === "blocked" && <Badge tone="danger">Blocked</Badge>}
                      {t.milestone_id && <span className="inline-flex items-center gap-0.5"><Flag className="size-3" />{ms[t.milestone_id]}</span>}
                    </div>
                    {canEdit && <Select aria-label={`Move "${t.title}"`} value={t.column} onChange={(e) => move.mutate({ id: t.id, col: e.target.value as Col })} className="mt-2 h-7 text-xs">{COLS.map(([c, l]) => <option key={c} value={c}>{l}</option>)}</Select>}
                  </div>
                ))}
                {jcards.map((j) => (
                  <a key={j.key} href={j.url || undefined} target="_blank" rel="noreferrer" className="block rounded-lg border border-dashed bg-surface p-3 text-sm hover:bg-surface-2" title="From Jira (read-only)">
                    <div className="flex items-center gap-1 text-xs font-medium text-info">{j.key} · Jira<ExternalLink className="size-3" /></div>
                    <div className="mt-0.5">{j.summary}</div>
                    <div className="mt-1 text-xs text-muted">{j.assignee_name || "Unassigned"} · {j.status}{j.points ? ` · ${j.points} pts` : ""}</div>
                  </a>
                ))}
              </div>
            </div>
          );
        })}
      </div>
      {adding && <TaskDialog p={p} col={adding} people={people} onClose={() => { setAdding(null); onChange(); }} />}
    </>
  );
}

function TaskDialog({ p, col, people, onClose }: { p: PFull; col: Col; people: { id: string; name: string }[]; onClose: () => void }) {
  const [f, setF] = useState({ title: "", details: "", assignee_id: "", due_date: "", priority: "medium", milestone_id: "" });
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () => post(`/projects/${p.id}/tasks`, { ...f, column: col, assignee_id: f.assignee_id || null, due_date: f.due_date || null, milestone_id: f.milestone_id || null }),
    onSuccess: () => { toast.success("Task added."); onClose(); },
    onError: (e) => setError((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Add a task" description={`To ${COLS.find((c) => c[0] === col)?.[1]} in ${p.name}`}>
        <div className="space-y-4">
          <Field label="Task"><Input value={f.title} onChange={set("title")} maxLength={120} autoFocus /></Field>
          <Field label="Details (optional)"><Input value={f.details} onChange={set("details")} maxLength={500} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Who"><Select value={f.assignee_id} onChange={set("assignee_id")}><option value="">No one yet</option>{people.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select></Field>
            <Field label="Due"><Input type="date" value={f.due_date} onChange={set("due_date")} /></Field>
            <Field label="Priority"><Select value={f.priority} onChange={set("priority")}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select></Field>
            <Field label="Milestone"><Select value={f.milestone_id} onChange={set("milestone_id")}><option value="">None</option>{p.milestones.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select></Field>
          </div>
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={() => (f.title.trim().length < 2 ? setError("Write what needs doing.") : save.mutate())} loading={save.isPending}>Add task</Button></div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Timeline({ p, onChange }: { p: PFull; onChange: () => void }) {
  const [f, setF] = useState({ name: "", due_date: "" });
  const add = useMutation({ mutationFn: () => post(`/projects/${p.id}/milestones`, f), onSuccess: () => { setF({ name: "", due_date: "" }); onChange(); }, onError: (e) => toast.error((e as Error).message) });
  const toggle = useMutation({ mutationFn: (m: Milestone) => patch(`/projects/${p.id}/milestones/${m.id}`, { name: m.name, due_date: m.due_date, done: !m.done }), onSuccess: onChange });
  const del = useMutation({ mutationFn: (m: Milestone) => api(`/projects/${p.id}/milestones/${m.id}`, { method: "DELETE" }), onSuccess: onChange });
  const today = new Date().toISOString().slice(0, 10);
  const dates = [p.start_date, p.end_date, ...p.milestones.map((m) => m.due_date), ...p.tasks.map((t) => t.due_date)].filter(Boolean) as string[];
  const lo = dates.length ? dates.reduce((a, b) => (a < b ? a : b)) : today;
  const hi = dates.length ? dates.reduce((a, b) => (a > b ? a : b)) : today;
  const span = Math.max(1, (new Date(hi).getTime() - new Date(lo).getTime()) / 86400000);
  const pos = (d: string) => `${Math.min(100, Math.max(0, ((new Date(d).getTime() - new Date(lo).getTime()) / 86400000 / span) * 100))}%`;
  const rows = useMemo(() => {
    const by: Record<string, PTask[]> = {};
    for (const t of p.tasks) if (t.due_date) (by[t.assignee_name || "No one"] ||= []).push(t);
    return Object.entries(by);
  }, [p.tasks]);
  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
      <Card>
        <CardHeader title="Timeline" description={`${fmtDate(lo)} – ${fmtDate(hi)}`} icon={GanttChart} />
        <CardBody>
          <div className="relative mb-6 h-8">
            <div className="absolute inset-x-0 top-4 h-1 rounded bg-surface-2" />
            {p.start_date && p.end_date && <div className="absolute top-4 h-1 rounded bg-primary/40" style={{ left: pos(p.start_date), width: `calc(${pos(p.end_date)} - ${pos(p.start_date)})` }} />}
            {today >= lo && today <= hi && <div className="absolute top-0 h-8 w-px bg-danger" style={{ left: pos(today) }} title="Today" />}
            {p.milestones.map((m) => (
              <div key={m.id} className="absolute -translate-x-1/2" style={{ left: pos(m.due_date), top: 6 }} title={`${m.name} · ${fmtDate(m.due_date)}`}>
                <Flag className={cn("size-4", m.done ? "text-success" : m.due_date < today ? "text-danger" : "text-primary")} />
              </div>
            ))}
          </div>
          <div className="space-y-3">
            {rows.length ? rows.map(([who, ts]) => (
              <div key={who} className="flex items-center gap-3 text-sm">
                <div className="w-28 shrink-0 truncate text-muted">{who}</div>
                <div className="relative h-6 flex-1 rounded bg-surface-2/60">
                  {ts.map((t) => <div key={t.id} title={`${t.title} · ${fmtDate(t.due_date)}`} className={cn("absolute top-1 size-4 -translate-x-1/2 rounded-full border-2 border-surface", t.status === "done" ? "bg-success" : t.overdue ? "bg-danger" : "bg-primary")} style={{ left: pos(t.due_date!) }} />)}
                </div>
              </div>
            )) : <p className="text-sm text-muted">Tasks with due dates show here by person.</p>}
          </div>
          <div className="mt-4 flex gap-4 text-xs text-muted"><span className="inline-flex items-center gap-1"><span className="size-2 rounded-full bg-primary" />open</span><span className="inline-flex items-center gap-1"><span className="size-2 rounded-full bg-danger" />overdue</span><span className="inline-flex items-center gap-1"><span className="size-2 rounded-full bg-success" />done</span><span className="inline-flex items-center gap-1"><span className="h-3 w-px bg-danger" />today</span></div>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Milestones" icon={Flag} />
        {p.milestones.length ? (
          <ul className="divide-y">{p.milestones.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-5 py-2.5 text-sm">
              <button disabled={!p.can_manage} onClick={() => toggle.mutate(m)} aria-label={m.done ? `Mark ${m.name} not done` : `Mark ${m.name} done`}><CheckCircle2 className={cn("size-5", m.done ? "text-success" : "text-muted/50")} /></button>
              <div className="min-w-0 flex-1"><div className={cn("font-medium", m.done && "text-muted line-through")}>{m.name}</div><div className={cn("text-xs", !m.done && m.due_date < today ? "text-danger" : "text-muted")}>{dayLabel(m.due_date)} · {m.tasks_done}/{m.tasks} tasks</div></div>
              {p.can_manage && <button onClick={() => confirm(`Remove ${m.name}?`) && del.mutate(m)} className="text-muted hover:text-danger" aria-label={`Remove ${m.name}`}><Trash2 className="size-4" /></button>}
            </li>))}</ul>
        ) : <Empty icon={Flag} title="No milestones yet" />}
        {p.can_manage && (
          <div className="flex gap-2 border-t p-3"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Beta release" aria-label="Milestone name" /><Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} className="w-40" aria-label="Milestone date" />
            <Button onClick={() => f.name.trim().length > 1 && f.due_date && add.mutate()} loading={add.isPending} aria-label="Add milestone"><Plus /></Button></div>
        )}
      </Card>
    </div>
  );
}

function HealthTab({ p, onChange }: { p: PFull; onChange: () => void }) {
  const rep = useMutation({ mutationFn: () => post<Report>(`/projects/${p.id}/report`), onSuccess: () => { onChange(); toast.success("Report ready."); }, onError: (e) => toast.error((e as Error).message) });
  const tone: Record<string, Tone> = { red: "danger", amber: "warning", info: "info" };
  const extras = useQuery({ queryKey: ["extras"], queryFn: () => get<{ notion: boolean }>("/integrations/available") });
  const toNotion = useMutation({ mutationFn: () => post<{ url: string }>(`/projects/${p.id}/notion`), onSuccess: (x) => { toast.success("Sent to Notion."); if (x.url) window.open(x.url, "_blank", "noopener"); }, onError: (e) => toast.error((e as Error).message) });
  const r = p.reports[0];
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader title="Health" icon={HeartPulse} description={LEVEL[p.health.level][0]} />
        <CardBody className="space-y-2">
          {p.health.flags.length ? p.health.flags.map((f, i) => <div key={i} className="flex items-start gap-2 text-sm"><Badge tone={tone[f.level] || "neutral"}>{f.level === "info" ? "Soon" : f.level === "red" ? "Risk" : "Watch"}</Badge>{f.text}</div>)
            : <div className="flex items-center gap-2 text-sm text-success"><CheckCircle2 className="size-4" />Nothing overdue, blocked or late.</div>}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Weekly status report" icon={Sparkles} description={r ? `By ${r.by}, ${fmtDateTime(r.at)}` : "Written by AI from the board, milestones and Jira."}
          action={<div className="flex gap-2">{extras.data?.notion && <Button size="sm" variant="outline" onClick={() => toNotion.mutate()} loading={toNotion.isPending}>Send to Notion</Button>}
            <Button size="sm" variant="soft" onClick={() => rep.mutate()} loading={rep.isPending}>{r ? "Write a new one" : "Write report"}</Button></div>} />
        <CardBody>
          {r ? (
            <div className="space-y-3 text-sm">
              <div className="flex items-start gap-2"><Badge tone={r.status === "on_track" ? "success" : r.status === "at_risk" ? "warning" : "danger"}>{r.status.replace("_", " ")}</Badge><span className="font-medium">{r.headline}</span></div>
              {([["Done", r.done], ["Next", r.next], ["Risks", r.risks], ["Needs a decision", r.asks]] as const).filter(([, l]) => l.length).map(([h, l]) => (
                <div key={h}><div className="text-xs font-semibold uppercase text-muted">{h}</div><ul className="list-disc pl-5">{l.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
              ))}
            </div>
          ) : <p className="text-sm text-muted">No report yet.</p>}
        </CardBody>
      </Card>
    </div>
  );
}

function SettingsTab({ p, onChange }: { p: PFull; onChange: () => void }) {
  const [f, setF] = useState({ name: p.name, description: p.description || "", start_date: p.start_date || "", end_date: p.end_date || "", status: p.status, jira_project_key: p.jira_project_key || "" });
  const [members, setMembers] = useState<string[]>(p.member_ids);
  const save = useMutation({
    mutationFn: () => patch(`/projects/${p.id}`, { ...f, start_date: f.start_date || null, end_date: f.end_date || null, member_ids: members }),
    onSuccess: () => { onChange(); toast.success("Saved."); }, onError: (e) => toast.error((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Card className="max-w-2xl">
      <CardBody className="space-y-4">
        <Field label="Name"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Description"><Input value={f.description} onChange={set("description")} /></Field>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Start"><Input type="date" value={f.start_date} onChange={set("start_date")} /></Field>
          <Field label="End"><Input type="date" value={f.end_date} onChange={set("end_date")} /></Field>
          <Field label="Status"><Select value={f.status} onChange={set("status")}><option value="planning">Planning</option><option value="active">Active</option><option value="on_hold">On hold</option><option value="done">Done</option><option value="archived">Archived</option></Select></Field>
          <Field label="Jira key"><Input value={f.jira_project_key} onChange={set("jira_project_key")} placeholder="COM" /></Field>
        </div>
        <div><div className="mb-1.5 text-sm font-medium">Members</div><PeoplePicker value={members} onChange={setMembers} exclude={p.owner_id} /></div>
        <div className="flex justify-end"><Button onClick={() => save.mutate()} loading={save.isPending}>Save changes</Button></div>
      </CardBody>
    </Card>
  );
}
