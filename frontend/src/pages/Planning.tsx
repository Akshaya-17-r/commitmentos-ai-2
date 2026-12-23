import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRightLeft, CalendarRange, Gauge, Lightbulb, Pencil, Sigma, Users } from "lucide-react";
import { toast } from "sonner";
import { get, patch, post, put } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, fmtDate } from "@/lib/utils";
import { BurnoutBadge, WhatIfCard } from "@/components/Extras";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Dialog, DialogContent, Empty, ErrorText, Field, Input, PageHeader, Spinner } from "@/components/ui";

interface Block { task_id: string; title: string; start: string; end: string; at_risk: boolean }
interface MyPlan {
  window: { start: string; end: string };
  capacity: { cap_h: number; open_h: number; meeting_h: number; leave_h: number; load: number | null; free_h: number; required_h: number; daily_cap_h: number };
  blocks: Block[]; at_risk: { id: string; title: string; due_date: string | null; short_h: number }[];
  tasks: { id: string; title: string; hours: number; estimated: boolean; due_date: string | null; source: string }[];
}
interface Person { id: string; name: string; designation: string | null; cap_h: number; open_h: number; meeting_h: number; leave_h: number; load: number | null; A: number; C: number; P: number; on_time: number; done: number; overloaded: boolean; skills: Record<string, number>; burnout?: { flag: boolean; reason: string | null } | null;
}
interface Team { window: { start: string; end: string; workdays: number; hours_per_day: number }; weights: Record<string, number>; items: Person[];
  measures: { finished_90d: number; miss_rate: number | null; mean_lateness_days: number | null; overload_share: number | null; load_cv: number | null } }
interface Ranked { id: string; name: string; designation: string | null; score: number; K: number; A: number; C: number; P: number; load: number | null; why: string; fits: boolean; away_on_due: boolean }
interface Handover { id: string; from_name: string; task_title: string; source: string; jira_key: string | null; due_date: string | null; hours: number; to_id: string | null; to_name: string | null; score: number | null; why: string; status: string; leave: { start: string; end: string }; decided_note: string | null }

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const h = (x: number) => `${Math.round(x * 10) / 10} h`;

function LoadBar({ load }: { load: number | null }) {
  const v = load == null ? 1.2 : load;
  return (
    <div className="flex items-center gap-2" title="Load = (open work + meetings) ÷ capacity">
      <div className="h-2 w-28 rounded-full bg-surface-2"><div className={cn("h-2 rounded-full", v > 1 ? "bg-danger" : v > 0.8 ? "bg-warning" : "bg-success")} style={{ width: `${Math.min(100, v * 100)}%` }} /></div>
      <span className={cn("w-12 text-right text-xs tabular-nums", v > 1 && "font-semibold text-danger")}>{load == null ? "no time" : pct(load)}</span>
    </div>
  );
}

export default function PlanningPage() {
  const { user } = useAuth();
  const leader = !!user && ["team_lead", "manager", "hr"].includes(user.role);
  const [tab, setTab] = useState<"mine" | "team" | "who" | "handover">("mine");
  const ho = useQuery({ queryKey: ["handovers"], queryFn: () => get<{ to_decide: Handover[]; about_me: Handover[] }>("/planning/handovers") });
  const pending = ho.data?.to_decide.length || 0;
  const tabs: [typeof tab, string, typeof Gauge][] = [["mine", "My plan", CalendarRange], ...(leader ? [["team", "Team load", Users], ["who", "Who should take it?", Lightbulb]] as [typeof tab, string, typeof Gauge][] : []), ["handover", pending ? `Handovers (${pending})` : "Handovers", ArrowRightLeft]];
  return (
    <div>
      <PageHeader title="Planning" description="Your work placed into your free time, each person's real load, and who has room for new work. Nothing moves without someone approving it." />
      <div className="mb-4 flex flex-wrap gap-1 rounded-lg border bg-surface p-1" role="tablist">
        {tabs.map(([k, l, I]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}><I className="size-4" />{l}</button>)}
      </div>
      {tab === "mine" && <MyPlanTab />}
      {tab === "team" && leader && <TeamTab />}
      {tab === "who" && leader && <WhoTab />}
      {tab === "handover" && <HandoverTab data={ho.data} loading={ho.isLoading} />}
    </div>
  );
}

function MyPlanTab() {
  const qc = useQueryClient();
  const [days, setDays] = useState(10);
  const q = useQuery({ queryKey: ["my-plan", days], queryFn: () => get<MyPlan>(`/planning/my-plan?days=${days}`) });
  const est = useMutation({ mutationFn: ({ id, hours }: { id: string; hours: number }) => patch(`/tasks/${id}`, { estimate_hours: hours }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["my-plan"] }); qc.invalidateQueries({ queryKey: ["tasks"] }); toast.success("Saved."); }, onError: (e) => toast.error((e as Error).message) });
  if (q.isLoading) return <Spinner />;
  if (!q.data) return <Card className="p-5 text-sm text-danger">{(q.error as Error)?.message}</Card>;
  const p = q.data;
  const byDay: Record<string, Block[]> = {};
  for (const b of p.blocks) (byDay[b.start.slice(0, 10)] ||= []).push(b);
  const c = p.capacity;
  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
      <Card>
        <CardHeader title="Your plan" icon={CalendarRange} description={`${fmtDate(p.window.start)} – ${fmtDate(p.window.end)} · up to ${c.daily_cap_h} h of task work a day, around meetings, lunch and leave`}
          action={<select aria-label="Days to plan" value={days} onChange={(e) => setDays(+e.target.value)} className="h-8 rounded-md border bg-surface px-2 text-sm"><option value={5}>5 days</option><option value={10}>10 days</option><option value={20}>20 days</option></select>} />
        {p.blocks.length ? (
          <div className="divide-y">
            {Object.entries(byDay).map(([d, bs]) => (
              <div key={d} className="flex gap-4 px-5 py-3">
                <div className="w-24 shrink-0 text-sm font-medium">{new Date(d + "T00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}</div>
                <ul className="flex-1 space-y-1.5">{bs.map((b, i) => (
                  <li key={i} className={cn("flex items-center gap-3 rounded-md px-2.5 py-1.5 text-sm", b.at_risk ? "bg-danger-soft" : "bg-surface-2")}>
                    <span className="w-24 shrink-0 tabular-nums text-xs text-muted">{b.start.slice(11, 16)}–{b.end.slice(11, 16)}</span>
                    <span className="flex-1">{b.title}</span>{b.at_risk && <Badge tone="danger">Late</Badge>}
                  </li>))}</ul>
              </div>
            ))}
          </div>
        ) : <Empty icon={CalendarRange} title="Nothing to plan" text="Open tasks will be placed into your free time here." />}
      </Card>
      <div className="space-y-6">
        <Card>
          <CardHeader title="Your load" icon={Gauge} />
          <CardBody className="space-y-2 text-sm">
            <LoadBar load={c.load} />
            <div className="grid grid-cols-2 gap-y-1 text-muted">
              <span>Capacity</span><span className="text-right tabular-nums text-fg">{h(c.cap_h)}</span>
              <span>Open work</span><span className="text-right tabular-nums text-fg">{h(c.open_h)}</span>
              <span>Meetings</span><span className="text-right tabular-nums text-fg">{h(c.meeting_h)}</span>
              {c.leave_h > 0 && <><span>Leave</span><span className="text-right tabular-nums text-fg">{h(c.leave_h)}</span></>}
              <span>Free time</span><span className="text-right tabular-nums text-fg">{h(c.free_h)}</span>
            </div>
          </CardBody>
        </Card>
        {p.at_risk.length > 0 && (
          <Card className="border-danger/40">
            <CardHeader title="May miss the due date" icon={AlertTriangle} />
            <ul className="divide-y">{p.at_risk.map((r) => <li key={r.id} className="px-5 py-2.5 text-sm"><div className="font-medium">{r.title}</div><div className="text-xs text-muted">Due {fmtDate(r.due_date)}{r.short_h ? ` · ${h(r.short_h)} won't fit` : ""}</div></li>)}</ul>
          </Card>
        )}
        <Card>
          <CardHeader title="How long will each take?" icon={Pencil} description="Better estimates make a better plan. Guesses are fine." />
          <ul className="max-h-80 divide-y overflow-y-auto">{p.tasks.map((t) => <EstimateRow key={t.id} t={t} onSave={(hours) => est.mutate({ id: t.id, hours })} />)}</ul>
        </Card>
      </div>
    </div>
  );
}

function EstimateRow({ t, onSave }: { t: MyPlan["tasks"][number]; onSave: (h: number) => void }) {
  const [v, setV] = useState(String(t.hours));
  return (
    <li className="flex items-center gap-2 px-5 py-2 text-sm">
      <span className="min-w-0 flex-1 truncate" title={t.title}>{t.title}{!t.estimated && <span className="ml-1 text-xs text-muted">(guess)</span>}</span>
      <Input aria-label={`Hours for ${t.title}`} type="number" min={0.25} step={0.5} value={v} onChange={(e) => setV(e.target.value)} className="h-8 w-20" />
      <Button size="sm" variant="outline" disabled={!(+v > 0) || +v === t.hours} onClick={() => onSave(+v)}>Save</Button>
    </li>
  );
}

function TeamTab() {
  const [days, setDays] = useState(10);
  const [editing, setEditing] = useState<Person | null>(null);
  const q = useQuery({ queryKey: ["team-load", days], queryFn: () => get<Team>(`/planning/team?days=${days}`) });
  if (q.isLoading) return <Spinner />;
  if (!q.data) return <Card className="p-5 text-sm text-danger">{(q.error as Error)?.message}</Card>;
  const t = q.data;
  const m = t.measures;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[["Finished late (90 days)", pct(m.miss_rate), m.finished_90d ? `${m.finished_90d} tasks with a due date` : "No finished tasks yet"],
          ["Average days late", m.mean_lateness_days == null ? "—" : m.mean_lateness_days.toFixed(1), "Across finished tasks"],
          ["Overbooked this week", pct(m.overload_share), "Share of people with load over 100%"],
          ["Spread of load", m.load_cv == null ? "—" : m.load_cv.toFixed(2), "0 = everyone equally busy"]].map(([l, v, hint]) => (
          <Card key={l} className="p-4"><div className="text-xs text-muted">{l}</div><div className="mt-1 text-2xl font-semibold tabular-nums">{v}</div><div className="mt-1 text-xs text-muted">{hint}</div></Card>
        ))}
      </div>
      <Card>
        <CardHeader title="Team load" icon={Users} description={`${t.window.workdays} working days × ${t.window.hours_per_day} h, minus leave. Load = (open work + meetings) ÷ capacity. Hours only — no event titles.`}
          action={<select aria-label="Window" value={days} onChange={(e) => setDays(+e.target.value)} className="h-8 rounded-md border bg-surface px-2 text-sm"><option value={5}>5 days</option><option value={10}>10 days</option><option value={20}>20 days</option></select>} />
        {t.items.length ? (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead className="text-left text-xs text-muted"><tr className="border-b"><th className="px-5 py-2 font-medium">Person</th><th className="px-3 py-2 font-medium">Load</th><th className="px-3 py-2 text-right font-medium">Capacity</th><th className="px-3 py-2 text-right font-medium">Open work</th><th className="px-3 py-2 text-right font-medium">Meetings</th><th className="px-3 py-2 text-right font-medium">Leave</th><th className="px-3 py-2 text-right font-medium" title="(on time + 4) ÷ (done + 5)">On-time record</th><th className="px-3 py-2 font-medium">Skills</th></tr></thead>
            <tbody className="divide-y">{t.items.map((p) => (
              <tr key={p.id}>
                <td className="px-5 py-2.5"><div className="flex items-center gap-2"><Avatar name={p.name} className="size-7" /><div><div className="flex items-center gap-2 font-medium">{p.name}<BurnoutBadge b={p.burnout} /></div><div className="text-xs text-muted">{p.burnout?.flag ? p.burnout.reason : p.designation}</div></div></div></td>
                <td className="px-3"><LoadBar load={p.load} /></td>
                <td className="px-3 text-right tabular-nums">{h(p.cap_h)}</td><td className="px-3 text-right tabular-nums">{h(p.open_h)}</td>
                <td className="px-3 text-right tabular-nums">{h(p.meeting_h)}</td><td className="px-3 text-right tabular-nums">{p.leave_h ? h(p.leave_h) : "—"}</td>
                <td className="px-3 text-right tabular-nums" title={`${p.on_time} of ${p.done} finished on time`}>{pct(p.P)}</td>
                <td className="px-3"><button onClick={() => setEditing(p)} className="flex flex-wrap items-center gap-1 text-left text-xs hover:underline" aria-label={`Edit skills for ${p.name}`}>
                  {Object.keys(p.skills).length ? Object.entries(p.skills).map(([k, v]) => <Badge key={k} tone={v >= 0.7 ? "success" : "neutral"}>{k} {v}</Badge>) : <span className="text-muted">Add skills</span>}</button></td>
              </tr>))}</tbody>
          </table></div>
        ) : <Empty icon={Users} title="No one in your team yet" />}
      </Card>
      {t.items.length > 1 && <WhatIfCard people={t.items.map((p) => ({ id: p.id, name: p.name }))} />}
      {editing && <SkillsDialog p={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function SkillsDialog({ p, onClose }: { p: Person; onClose: () => void }) {
  const qc = useQueryClient();
  const [rows, setRows] = useState<[string, string][]>([...Object.entries(p.skills).map(([k, v]) => [k, String(v)] as [string, string]), ["", ""]]);
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () => put(`/planning/skills/${p.id}`, { skills: Object.fromEntries(rows.filter(([k]) => k.trim()).map(([k, v]) => [k.trim(), +v])) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["team-load"] }); toast.success("Skills saved."); onClose(); }, onError: (e) => setError((e as Error).message),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Skills: ${p.name}`} description="0 = none, 0.5 = can do it, 1 = expert. Used to suggest who should take a task.">
        <div className="space-y-2">
          {rows.map(([k, v], i) => (
            <div key={i} className="flex gap-2">
              <Input aria-label="Skill" placeholder="python" value={k} onChange={(e) => setRows(rows.map((r, j): [string, string] => (j === i ? [e.target.value, r[1]] : r)).concat(i === rows.length - 1 && e.target.value ? [["", ""] as [string, string]] : []))} />
              <Input aria-label={`Level for ${k || "skill"}`} type="number" min={0} max={1} step={0.1} value={v} onChange={(e) => setRows(rows.map((r, j): [string, string] => (j === i ? [r[0], e.target.value] : r)))} className="w-24" />
            </div>
          ))}
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2 pt-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={() => save.mutate()} loading={save.isPending}>Save skills</Button></div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function WhoTab({ initial }: { initial?: { skill?: string; due_date?: string; estimate_hours?: string } }) {
  const [f, setF] = useState({ skill: initial?.skill || "", due_date: initial?.due_date || "", estimate_hours: initial?.estimate_hours || "" });
  const skills = useQuery({ queryKey: ["skill-names"], queryFn: () => get<{ items: string[] }>("/planning/skills") });
  const r = useMutation({ mutationFn: () => post<{ items: Ranked[]; weights: Record<string, number>; message?: string }>("/planning/recommend",
    { skill: f.skill || null, due_date: f.due_date || null, estimate_hours: f.estimate_hours ? +f.estimate_hours : null }), onError: (e) => toast.error((e as Error).message) });
  const w = r.data?.weights;
  return (
    <div className="grid gap-6 xl:grid-cols-[340px_1fr]">
      <Card>
        <CardHeader title="New task" icon={Lightbulb} description="Who has the skill and the room for it?" />
        <CardBody className="space-y-3">
          <Field label="Skill it needs (optional)"><Input list="skill-list" value={f.skill} onChange={(e) => setF({ ...f, skill: e.target.value })} placeholder="python" /></Field>
          <datalist id="skill-list">{skills.data?.items.map((s) => <option key={s} value={s} />)}</datalist>
          <Field label="Due date"><Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
          <Field label="Hours of work (optional)"><Input type="number" min={0.25} step={0.5} value={f.estimate_hours} onChange={(e) => setF({ ...f, estimate_hours: e.target.value })} /></Field>
          <Button className="w-full" onClick={() => r.mutate()} loading={r.isPending}>Suggest people</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Best fit first" icon={Sigma} description={w ? `Score = ${w.K} × skill + ${w.A} × free of meetings/leave + ${w.C} × spare capacity + ${w.P} × on-time record` : "Each suggestion shows why."} />
        {r.data ? (r.data.items.length ? (
          <ol className="divide-y">{r.data.items.map((x, i) => (
            <li key={x.id} className="flex items-start gap-4 px-5 py-3 text-sm">
              <span className="mt-1 w-5 text-right text-xs font-semibold text-muted">{i + 1}</span>
              <Avatar name={x.name} className="size-8" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{x.name}</span><span className="text-xs text-muted">{x.designation}</span>
                  {x.away_on_due && <Badge tone="danger">Away on due date</Badge>}{!x.fits && !x.away_on_due && <Badge tone="warning">Tight</Badge>}</div>
                <div className="mt-0.5 text-xs text-muted">{x.why}</div>
                <div className="mt-1.5 flex flex-wrap gap-1.5 text-xs">{(["K", "A", "C", "P"] as const).map((k) => <span key={k} className="rounded bg-surface-2 px-1.5 py-0.5 tabular-nums">{{ K: "skill", A: "free", C: "spare", P: "on time" }[k]} {x[k].toFixed(2)}</span>)}</div>
              </div>
              <div className="text-right"><div className="text-lg font-semibold tabular-nums">{x.score.toFixed(2)}</div><div className="text-xs text-muted">score</div></div>
            </li>))}</ol>
        ) : <Empty icon={Users} title={r.data.message || "No one to suggest"} />) : <Empty icon={Lightbulb} title="Fill in the task and press Suggest" text="People are ranked by skill, free time and spare capacity." />}
        {r.data?.items.length ? <div className="border-t px-5 py-3 text-xs text-muted">Then assign it from <Link className="text-primary hover:underline" to="/delegate">Delegate</Link>.</div> : null}
      </Card>
    </div>
  );
}

function HandoverTab({ data, loading }: { data?: { to_decide: Handover[]; about_me: Handover[] }; loading: boolean }) {
  const qc = useQueryClient();
  const [pick, setPick] = useState<Record<string, string>>({});
  const team = useQuery({ queryKey: ["delegation-people"], queryFn: () => get<{ items: { id: string; name: string }[] }>("/delegation/people"), enabled: !!data?.to_decide.length });
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => post<{ handover: Handover; jira_url?: string }>(`/planning/handovers/${id}`, { approve, to_id: pick[id] || null }),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["handovers"] }); toast.success(r.handover.decided_note || (r.handover.status === "approved" ? `Handed to ${r.handover.to_name}.` : "Kept with them.")); if (r.jira_url) window.open(r.jira_url, "_blank", "noopener"); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (loading) return <Spinner />;
  const tone: Record<string, "success" | "neutral" | "warning"> = { approved: "success", kept: "neutral", pending: "warning", stale: "neutral" };
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="To decide" icon={ArrowRightLeft} description="When you approve leave, work that can't be finished before it starts — and is due before they're back — is listed here with the best person to take it. Nothing moves until you approve." />
        {data?.to_decide.length ? (
          <ul className="divide-y">{data.to_decide.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center gap-4 px-5 py-3 text-sm">
              <div className="min-w-0 flex-1">
                <div className="font-medium">{x.task_title} {x.jira_key && <Badge tone="info">Jira</Badge>}</div>
                <div className="text-xs text-muted">{x.from_name} is away {fmtDate(x.leave.start)}–{fmtDate(x.leave.end)} · due {fmtDate(x.due_date)} · {h(x.hours)}</div>
                <div className="mt-0.5 text-xs text-muted">{x.to_name ? `Suggested: ${x.to_name} (score ${x.score?.toFixed(2)}) — ${x.why}` : x.why}</div>
              </div>
              {!x.jira_key && <select aria-label={`Who takes ${x.task_title}`} value={pick[x.id] || x.to_id || ""} onChange={(e) => setPick({ ...pick, [x.id]: e.target.value })} className="h-8 rounded-md border bg-surface px-2 text-sm">
                <option value="">Choose…</option>{team.data?.items.filter((p) => p.name !== x.from_name).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}
              <Button size="sm" variant="outline" onClick={() => decide.mutate({ id: x.id, approve: false })}>Keep with {x.from_name.split(" ")[0]}</Button>
              <Button size="sm" onClick={() => decide.mutate({ id: x.id, approve: true })} disabled={!x.jira_key && !(pick[x.id] || x.to_id)}>{x.jira_key ? "Reassign in Jira" : "Hand over"}</Button>
            </li>))}</ul>
        ) : <Empty icon={ArrowRightLeft} title="Nothing to decide" />}
      </Card>
      {data?.about_me.length ? (
        <Card>
          <CardHeader title="Your work while you're away" icon={CalendarRange} />
          <ul className="divide-y">{data.about_me.map((x) => <li key={x.id} className="flex items-center gap-3 px-5 py-2.5 text-sm"><span className="flex-1">{x.task_title}</span><span className="text-xs text-muted">{x.status === "approved" && x.to_name ? `to ${x.to_name}` : ""}</span><Badge tone={tone[x.status] || "neutral"}>{x.status === "kept" ? "stays with you" : x.status}</Badge></li>)}</ul>
        </Card>
      ) : null}
    </div>
  );
}
