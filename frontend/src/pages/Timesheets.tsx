import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ChevronLeft, ChevronRight, Clock, Plus, Send, Sigma, Trash2, Undo2, Users } from "lucide-react";
import { toast } from "sonner";
import { get, post, put } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, fmtDate } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader, Empty, Input, PageHeader, Select, Spinner, type Tone } from "@/components/ui";

interface Row { key: string; task_id: string | null; project_id: string | null; label: string; hours: Record<string, number> }
interface Week {
  week: string; days: string[]; today: string; owner: { id: string; name: string }; status: "draft" | "submitted" | "approved" | "rejected";
  note: string | null; decided_by_name: string | null; rows: Row[]; per_day: Record<string, number>; expected: Record<string, number>;
  total: number; expected_total: number; editable: boolean; can_decide: boolean;
  suggest?: { tasks: { id: string; title: string }[]; projects: { id: string; name: string }[] }; short_days?: string[];
}
interface Sheet { id: string; user_id: string; name: string; week: string; status: string; total_hours: number; short_days: string[]; note: string | null }

const STATUS: Record<Week["status"], [string, Tone]> = { draft: ["Not submitted", "neutral"], submitted: ["Waiting for approval", "warning"], approved: ["Approved", "success"], rejected: ["Sent back", "danger"] };
const addDays = (iso: string, n: number) => { const d = new Date(iso + "T00:00"); d.setDate(d.getDate() + n); return d.toLocaleDateString("en-CA"); };
const mondayOf = (iso: string) => { const d = new Date(iso + "T00:00"); const wd = (d.getDay() + 6) % 7; d.setDate(d.getDate() - wd); return d.toLocaleDateString("en-CA"); };
const weekday = (iso: string) => new Date(iso + "T00:00").toLocaleDateString(undefined, { weekday: "short" });
const dayHead = (iso: string) => new Date(iso + "T00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric" });

export default function TimesheetsPage() {
  const { user } = useAuth();
  const leader = !!user && ["team_lead", "manager", "hr"].includes(user.role);
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as "week" | "approvals" | "effort") || "week";
  const setTab = (t: string) => setParams((p) => { p.set("tab", t); return p; });
  const tabs: [string, string, typeof Clock][] = [["week", "My week", Clock], ...(leader ? [["approvals", "Approvals", Users]] as [string, string, typeof Clock][] : []), ["effort", "Planned vs actual", Sigma]];
  return (
    <div>
      <PageHeader title="Timesheets" description="Log your hours each week and submit them to your approver. Logged hours also make your plan and estimates more accurate." />
      <div className="mb-4 flex flex-wrap gap-1 rounded-lg border bg-surface p-1" role="tablist">
        {tabs.map(([k, l, I]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}><I className="size-4" />{l}</button>)}
      </div>
      {tab === "week" && <WeekTab initial={params.get("week")} />}
      {tab === "approvals" && leader && <ApprovalsTab />}
      {tab === "effort" && <EffortTab />}
    </div>
  );
}

function WeekTab({ initial, userId }: { initial?: string | null; userId?: string }) {
  const qc = useQueryClient();
  const today = new Date().toLocaleDateString("en-CA");
  const [week, setWeek] = useState(mondayOf(initial || today));
  const key = ["timesheet", week, userId || "me"];
  const q = useQuery({ queryKey: key, queryFn: () => get<Week>(`/timesheets/week?start=${week}${userId ? `&user_id=${userId}` : ""}`) });
  const [rows, setRows] = useState<Row[]>([]);
  const [dirty, setDirty] = useState(false);
  const [day, setDay] = useState<string | null>(null);
  useEffect(() => { if (q.data) { setRows(q.data.rows); setDirty(false); } }, [q.data]);
  const save = useMutation({
    mutationFn: () => put<Week>("/timesheets/week", { start: week, rows: rows.map((r) => ({ task_id: r.task_id, project_id: r.project_id, label: r.label, hours: r.hours })) }),
    onSuccess: (d) => { qc.setQueryData(key, d); qc.invalidateQueries({ queryKey: ["tasks"] }); toast.success("Saved."); }, onError: (e) => toast.error((e as Error).message),
  });
  const submit = useMutation({
    mutationFn: async () => { if (dirty) await save.mutateAsync(); return post<Week>("/timesheets/submit", { start: week }); },
    onSuccess: (d) => { qc.setQueryData(key, d); toast.success(d.short_days?.length ? `Submitted. ${d.short_days.length} day(s) are under the usual hours — that's fine if you were off.` : "Submitted for approval."); },
    onError: (e) => toast.error((e as Error).message),
  });
  const withdraw = useMutation({ mutationFn: () => post<Week>("/timesheets/withdraw", { start: week }), onSuccess: (d) => qc.setQueryData(key, d), onError: (e) => toast.error((e as Error).message) });
  if (q.isLoading) return <Spinner />;
  if (!q.data) return <Card className="p-5 text-sm text-danger">{(q.error as Error)?.message}</Card>;
  const w = q.data;
  const ed = w.editable;
  const perDay = Object.fromEntries(w.days.map((d) => [d, rows.reduce((s, r) => s + (r.hours[d] || 0), 0)]));
  const total = Object.values(perDay).reduce((a, b) => a + b, 0);
  const setCell = (i: number, d: string, v: string) => { setRows(rows.map((r, j) => (j === i ? { ...r, hours: { ...r.hours, [d]: Math.max(0, Math.min(24, +v || 0)) } } : r))); setDirty(true); };
  const addRow = (value: string) => {
    if (!value) return;
    const [kind, id] = value.split(":");
    const s = w.suggest!;
    const r: Row = kind === "t" ? { key: id, task_id: id, project_id: null, label: s.tasks.find((t) => t.id === id)!.title, hours: {} }
      : kind === "p" ? { key: "p:" + id, task_id: null, project_id: id, label: s.projects.find((p) => p.id === id)!.name, hours: {} }
      : { key: "o:" + Date.now(), task_id: null, project_id: null, label: "", hours: {} };
    setRows([...rows, r]); setDirty(true);
  };
  const used = new Set(rows.map((r) => r.key));
  const pickDay = day && w.days.includes(day) ? day : (w.days.includes(w.today) ? w.today : w.days[0]);
  return (
    <Card>
      <CardHeader title={userId ? `${w.owner.name}: week of ${fmtDate(w.week)}` : `Week of ${fmtDate(w.week)}`} icon={Clock}
        description={w.note ? `${w.status === "rejected" ? "Sent back" : "Note"}: ${w.note}` : `${total.toFixed(2).replace(/\.?0+$/, "")} h of ${w.expected_total} h expected`}
        action={<div className="flex items-center gap-2">
          <Badge tone={STATUS[w.status][1]}>{STATUS[w.status][0]}</Badge>
          <Button variant="outline" size="sm" aria-label="Previous week" onClick={() => setWeek(addDays(week, -7))}><ChevronLeft /></Button>
          <Button variant="outline" size="sm" onClick={() => setWeek(mondayOf(today))} disabled={week === mondayOf(today)}>This week</Button>
          <Button variant="outline" size="sm" aria-label="Next week" onClick={() => setWeek(addDays(week, 7))} disabled={week >= mondayOf(today)}><ChevronRight /></Button>
        </div>} />
      {/* Phones: one day at a time, big inputs. */}
      <div className="md:hidden">
        <div className="grid grid-cols-7 gap-1 border-b px-2 py-2" role="tablist" aria-label="Day">
          {w.days.map((d) => (
            <button key={d} role="tab" aria-selected={d === pickDay} onClick={() => setDay(d)}
              className={cn("flex flex-col items-center rounded-lg py-1.5 text-[11px]", d === pickDay ? "bg-primary text-primary-fg" : "text-muted", w.expected[d] === 0 && d !== pickDay && "opacity-60")}>
              <span>{weekday(d)}</span><span className="text-sm font-semibold">{+d.slice(8)}</span>
              <span className={cn("tabular-nums", d !== pickDay && w.expected[d] > 0 && d <= w.today && perDay[d] < w.expected[d] && "text-warning")}>{perDay[d] ? `${perDay[d]} h` : "–"}</span>
            </button>
          ))}
        </div>
        <ul className="divide-y">
          {rows.map((r, i) => (
            <li key={r.key} className="flex items-center gap-3 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                {!r.task_id && !r.project_id && ed
                  ? <Input aria-label="What was it?" value={r.label} placeholder="e.g. Team meeting" onChange={(e) => { setRows(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x))); setDirty(true); }} className="h-10" />
                  : <div className="text-sm">{r.label}{r.project_id && !r.task_id && <Badge tone="info" className="ml-2">Project</Badge>}</div>}
                <div className="text-xs text-muted">Week: {Object.values(r.hours).reduce((a, b) => a + b, 0) || 0} h</div>
              </div>
              {ed && pickDay <= w.today
                ? <input aria-label={`${r.label || "Other"} on ${dayHead(pickDay)}`} type="number" inputMode="decimal" min={0} max={24} step={0.25} value={r.hours[pickDay] || ""} placeholder="0"
                    onChange={(e) => setCell(i, pickDay, e.target.value)} className="h-11 w-20 rounded-lg border bg-surface px-2 text-center text-base tabular-nums focus-visible:outline-2 focus-visible:outline-primary" />
                : <span className="w-16 text-right tabular-nums">{r.hours[pickDay] ? `${r.hours[pickDay]} h` : "–"}</span>}
              {ed && <button aria-label={`Remove ${r.label || "row"}`} onClick={() => { setRows(rows.filter((_, j) => j !== i)); setDirty(true); }} className="p-2 text-muted hover:text-danger"><Trash2 className="size-4" /></button>}
            </li>
          ))}
        </ul>
        {rows.length > 0 && <div className="flex justify-between border-t bg-surface-2/50 px-4 py-2.5 text-sm font-medium"><span>{dayHead(pickDay)}: {perDay[pickDay] || 0} h{w.expected[pickDay] ? ` of ${w.expected[pickDay]} h` : ""}</span><span className="tabular-nums">Week {total} h</span></div>}
        {ed && pickDay > w.today && rows.length > 0 && <p className="px-4 pb-3 text-xs text-muted">You can log time for today and earlier days.</p>}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full text-sm">
          <thead><tr className="border-b text-xs text-muted">
            <th className="px-5 py-2 text-left font-medium">Work</th>
            {w.days.map((d) => <th key={d} className={cn("w-20 px-1 py-2 text-center font-medium", d === w.today && "text-primary", w.expected[d] === 0 && "opacity-60")}>{dayHead(d)}<div className="font-normal">{w.expected[d] ? `${w.expected[d]} h` : "off"}</div></th>)}
            <th className="w-16 px-3 text-right font-medium">Total</th><th className="w-10" />
          </tr></thead>
          <tbody className="divide-y">
            {rows.map((r, i) => (
              <tr key={r.key}>
                <td className="px-5 py-1.5">{!r.task_id && !r.project_id && ed
                  ? <Input aria-label="What was it?" value={r.label} placeholder="e.g. Team meeting" onChange={(e) => { setRows(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x))); setDirty(true); }} className="h-8" />
                  : <span className="flex items-center gap-2">{r.label}{r.project_id && !r.task_id && <Badge tone="info">Project</Badge>}</span>}</td>
                {w.days.map((d) => (
                  <td key={d} className="px-1 py-1.5 text-center">{ed && d <= w.today
                    ? <input aria-label={`${r.label || "Other"} on ${dayHead(d)}`} type="number" min={0} max={24} step={0.25} value={r.hours[d] || ""} onChange={(e) => setCell(i, d, e.target.value)}
                        className="h-8 w-16 rounded-md border bg-surface px-1.5 text-center tabular-nums focus-visible:outline-2 focus-visible:outline-primary" />
                    : <span className="tabular-nums">{r.hours[d] || ""}</span>}</td>
                ))}
                <td className="px-3 text-right font-medium tabular-nums">{Object.values(r.hours).reduce((a, b) => a + b, 0) || ""}</td>
                <td>{ed && <button aria-label={`Remove ${r.label || "row"}`} onClick={() => { setRows(rows.filter((_, j) => j !== i)); setDirty(true); }} className="text-muted hover:text-danger"><Trash2 className="size-4" /></button>}</td>
              </tr>
            ))}
            <tr className="bg-surface-2/50 font-medium">
              <td className="px-5 py-2">Day total</td>
              {w.days.map((d) => <td key={d} className={cn("px-1 text-center tabular-nums", w.expected[d] > 0 && d <= w.today && perDay[d] < w.expected[d] && "text-warning", perDay[d] > 12 && "text-danger")}>{perDay[d] || ""}</td>)}
              <td className="px-3 text-right tabular-nums">{total}</td><td />
            </tr>
          </tbody>
        </table>
      </div>
      {!rows.length && <Empty icon={Clock} title={ed ? "Add the work you did this week" : "No time logged this week"} />}
      {ed && w.suggest && (
        <CardBody className="flex flex-wrap items-center gap-2 border-t">
          <Select aria-label="Add a row" value="" onChange={(e) => addRow(e.target.value)} className="h-10 w-full sm:h-9 sm:w-72">
            <option value="">+ Add a row…</option>
            <optgroup label="My tasks">{w.suggest.tasks.filter((t) => !used.has(t.id)).map((t) => <option key={t.id} value={`t:${t.id}`}>{t.title}</option>)}</optgroup>
            <optgroup label="Projects">{w.suggest.projects.filter((p) => !used.has("p:" + p.id)).map((p) => <option key={p.id} value={`p:${p.id}`}>{p.name}</option>)}</optgroup>
            <option value="o:new">Other (meeting, support, training…)</option>
          </Select>
          <div className="flex w-full gap-2 sm:ml-auto sm:w-auto [&>button]:flex-1 sm:[&>button]:flex-none">
            <Button variant="outline" onClick={() => save.mutate()} loading={save.isPending} disabled={!dirty}>Save</Button>
            <Button onClick={() => submit.mutate()} loading={submit.isPending} disabled={!total}><Send />Submit week</Button>
          </div>
        </CardBody>
      )}
      {!userId && w.status === "submitted" && (
        <CardBody className="flex items-center gap-2 border-t text-sm text-muted">Waiting for your approver. <Button size="sm" variant="ghost" onClick={() => withdraw.mutate()}><Undo2 />Withdraw to change it</Button></CardBody>
      )}
    </Card>
  );
}

export function ApprovalsTab() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ts-approvals"], queryFn: () => get<{ pending: Sheet[]; missing_last_week: { id: string; name: string; week: string }[]; recent: Sheet[] }>("/timesheets/approvals") });
  const [open, setOpen] = useState<Sheet | null>(null);
  const [note, setNote] = useState("");
  const decide = useMutation({ mutationFn: ({ id, approve }: { id: string; approve: boolean }) => post(`/timesheets/${id}/decide`, { approve, note }),
    onSuccess: (_, v) => { qc.invalidateQueries({ queryKey: ["ts-approvals"] }); setOpen(null); setNote(""); toast.success(v.approve ? "Approved." : "Sent back."); }, onError: (e) => toast.error((e as Error).message) });
  if (q.isLoading) return <Spinner />;
  const d = q.data!;
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Waiting for you" icon={CheckCircle2} />
        {d.pending.length ? <ul className="divide-y">{d.pending.map((s) => (
          <li key={s.id} className="px-5 py-3 text-sm">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex-1"><span className="font-medium">{s.name}</span> · week of {fmtDate(s.week)} · <span className="tabular-nums">{s.total_hours} h</span>
                {s.short_days.length > 0 && <Badge tone="warning" className="ml-2">{s.short_days.length} short day(s)</Badge>}</div>
              <Button size="sm" variant="outline" onClick={() => setOpen(open?.id === s.id ? null : s)}>{open?.id === s.id ? "Hide" : "View"}</Button>
              <Button size="sm" onClick={() => decide.mutate({ id: s.id, approve: true })}>Approve</Button>
            </div>
            {open?.id === s.id && (
              <div className="mt-3 space-y-3">
                <WeekTab initial={s.week} userId={s.user_id} />
                <div className="flex gap-2"><Input aria-label="What needs fixing?" value={note} onChange={(e) => setNote(e.target.value)} placeholder="What needs fixing? (needed to send it back)" />
                  <Button variant="outline" onClick={() => decide.mutate({ id: s.id, approve: false })} disabled={note.trim().length < 3}>Send back</Button></div>
              </div>
            )}
          </li>))}</ul> : <Empty icon={CheckCircle2} title="Nothing to approve" />}
      </Card>
      {d.missing_last_week.length > 0 && (
        <Card><CardHeader title="Not submitted for last week" icon={Users} />
          <CardBody className="flex flex-wrap gap-2">{d.missing_last_week.map((m) => <Badge key={m.id} tone="warning">{m.name}</Badge>)}</CardBody></Card>
      )}
    </div>
  );
}

interface Effort { since: string; people: { id: string; name: string; logged_h: number; task_h: number; project_h: number; other_h: number; finished_with_both: number; actual_over_estimate: number | null }[];
  projects: { id: string; name: string; key: string; planned_h: number; logged_h: number }[]; tasks: { title: string; owner: string; estimate_h: number; actual_h: number; ratio: number }[] }

function EffortTab() {
  const [days, setDays] = useState(90);
  const q = useQuery({ queryKey: ["effort", days], queryFn: () => get<Effort>(`/timesheets/effort?days=${days}`) });
  const max = useMemo(() => Math.max(1, ...(q.data?.projects.map((p) => Math.max(p.planned_h, p.logged_h)) || [1])), [q.data]);
  if (q.isLoading) return <Spinner />;
  const e = q.data!;
  const ratio = (r: number | null) => (r == null ? "—" : r > 1.15 ? `takes ${Math.round((r - 1) * 100)}% longer` : r < 0.85 ? `takes ${Math.round((1 - r) * 100)}% less` : "about right");
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Projects: planned vs logged" icon={Sigma} description="Planned = sum of task estimates. Logged = hours on the project's tasks and the project itself."
          action={<Select aria-label="Period" value={String(days)} onChange={(ev) => setDays(+ev.target.value)} className="h-8 w-32"><option value="30">30 days</option><option value="90">90 days</option><option value="365">1 year</option></Select>} />
        {e.projects.length ? <ul className="divide-y">{e.projects.map((p) => (
          <li key={p.id} className="grid grid-cols-[1fr_2fr] items-center gap-4 px-5 py-3 text-sm">
            <div className="font-medium">{p.name} <span className="text-xs font-normal text-muted">{p.key}</span></div>
            <div className="space-y-1">
              <div className="flex items-center gap-2"><div className="h-2 rounded-full bg-primary/40" style={{ width: `${(p.planned_h / max) * 100}%` }} /><span className="text-xs tabular-nums text-muted">planned {p.planned_h} h</span></div>
              <div className="flex items-center gap-2"><div className={cn("h-2 rounded-full", p.logged_h > p.planned_h ? "bg-danger" : "bg-primary")} style={{ width: `${(p.logged_h / max) * 100}%` }} /><span className="text-xs tabular-nums">logged {p.logged_h} h</span></div>
            </div>
          </li>))}</ul> : <Empty icon={Sigma} title="No projects yet" />}
      </Card>
      <Card>
        <CardHeader title="People" icon={Users} description={`Since ${fmtDate(e.since)}. Estimates compare finished tasks that have both an estimate and logged time.`} />
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead className="text-left text-xs text-muted"><tr className="border-b"><th className="px-5 py-2 font-medium">Person</th><th className="px-3 text-right font-medium">Logged</th><th className="px-3 text-right font-medium">On tasks</th><th className="px-3 text-right font-medium">On projects</th><th className="px-3 text-right font-medium">Other</th><th className="px-3 font-medium">Work vs estimate</th></tr></thead>
          <tbody className="divide-y">{e.people.map((p) => (
            <tr key={p.id}><td className="px-5 py-2.5 font-medium">{p.name}</td><td className="px-3 text-right tabular-nums">{p.logged_h} h</td><td className="px-3 text-right tabular-nums">{p.task_h} h</td>
              <td className="px-3 text-right tabular-nums">{p.project_h} h</td><td className="px-3 text-right tabular-nums">{p.other_h} h</td>
              <td className="px-3">{p.finished_with_both ? `${ratio(p.actual_over_estimate)} (${p.finished_with_both} tasks)` : <span className="text-muted">not enough data</span>}</td></tr>))}</tbody>
        </table></div>
      </Card>
      {e.tasks.length > 0 && (
        <Card><CardHeader title="Recently finished tasks" icon={Plus} />
          <ul className="divide-y">{e.tasks.map((t, i) => <li key={i} className="flex items-center gap-3 px-5 py-2 text-sm"><span className="flex-1">{t.title} <span className="text-xs text-muted">· {t.owner}</span></span>
            <span className="tabular-nums text-muted">{t.estimate_h} h planned</span><span className={cn("w-24 text-right tabular-nums", t.ratio > 1.15 && "text-danger")}>{t.actual_h} h actual</span></li>)}</ul></Card>
      )}
    </div>
  );
}
