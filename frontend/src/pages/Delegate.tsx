import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, BellRing, ClipboardList, Pencil, Send, Sparkles, Trash2, UserRound } from "lucide-react";
import { toast } from "sonner";
import { api, get, patch, post } from "@/lib/api";
import type { DelegatedTask, Priority, TeamPerson } from "@/lib/types";
import { cn, dayLabel, fmtDateTime, timeLabel } from "@/lib/utils";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Dialog, DialogContent, Empty, ErrorText, Field, Input, PageHeader, Select, Spinner, Stat, type Tone } from "@/components/ui";

const STATUS: Record<string, [string, Tone]> = { open: ["Not started", "neutral"], in_progress: ["In progress", "info"], blocked: ["Blocked", "danger"], done: ["Done", "success"] };
type Summary = { open: number; overdue: number; blocked: number; done_7d: number };

export default function DelegatePage() {
  const qc = useQueryClient();
  const [state, setState] = useState<"open" | "done" | "all">("open");
  const [person, setPerson] = useState("");
  const people = useQuery({ queryKey: ["delegation-people"], queryFn: () => get<{ items: TeamPerson[] }>("/delegation/people") });
  const list = useQuery({ queryKey: ["delegation", state, person], queryFn: () => get<{ items: DelegatedTask[]; summary: Summary }>(`/delegation?state=${state}${person ? `&assignee=${person}` : ""}`), refetchInterval: 60_000 });
  const [editing, setEditing] = useState<DelegatedTask | null>(null);
  const [summary, setSummary] = useState<{ headline: string; points: string[]; suggestions: string[] } | null>(null);
  const refresh = () => ["delegation", "delegation-people", "dashboard"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const ai = useMutation({ mutationFn: () => post<typeof summary>("/delegation/summary"), onSuccess: setSummary, onError: (e) => toast.error((e as Error).message) });
  const s = list.data?.summary;

  return (
    <div>
      <PageHeader title="Delegate" description="Give tasks to your people and see where each one stands. Reminders go out by themselves before and after due dates." />
      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Open" value={s?.open ?? "–"} icon={ClipboardList} />
        <Stat label="Overdue" value={s?.overdue ?? "–"} icon={AlertTriangle} tone={s?.overdue ? "danger" : "neutral"} />
        <Stat label="Blocked" value={s?.blocked ?? "–"} icon={AlertTriangle} tone={s?.blocked ? "warning" : "neutral"} />
        <Stat label="Done in 7 days" value={s?.done_7d ?? "–"} icon={ClipboardList} tone="success" />
      </div>
      <div className="grid gap-6 xl:grid-cols-[380px_1fr]">
        <div className="space-y-6">
          <AssignForm people={people.data?.items || []} onDone={refresh} />
          <Card>
            <CardHeader title="Your people" description="Open tasks from every source; details stay private" icon={UserRound} />
            {people.isLoading ? <Spinner /> : !people.data?.items.length ? <Empty icon={UserRound} title="No one reports to you yet" /> : (
              <ul className="divide-y">
                {people.data.items.map((p) => (
                  <li key={p.id}>
                    <button onClick={() => setPerson(person === p.id ? "" : p.id)} className={cn("flex w-full items-center gap-3 px-5 py-2.5 text-left text-sm hover:bg-surface-2", person === p.id && "bg-primary-soft/60")}>
                      <Avatar name={p.name} className="size-7" />
                      <div className="min-w-0 flex-1"><div className="truncate font-medium">{p.name}</div><div className="text-xs text-muted">{p.open} open{p.overdue ? ` · ${p.overdue} overdue` : ""}</div></div>
                      {p.on_leave_today && <Badge tone="info">On leave</Badge>}
                      {p.overloaded && <Badge tone="warning">Overloaded</Badge>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <div className="space-y-6">
          <Card>
            <CardBody className="flex flex-wrap items-start gap-3">
              <Sparkles className="mt-0.5 size-5 text-primary" />
              <div className="min-w-0 flex-1 text-sm">
                {summary ? (<>
                  <div className="font-medium">{summary.headline}</div>
                  {summary.points.length > 0 && <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted">{summary.points.map((p, i) => <li key={i}>{p}</li>)}</ul>}
                  {summary.suggestions.length > 0 && <div className="mt-2"><div className="text-xs font-medium">Suggestions</div><ul className="list-disc pl-5 text-muted">{summary.suggestions.map((p, i) => <li key={i}>{p}</li>)}</ul></div>}
                </>) : <span className="text-muted">Get a plain summary of everything you've assigned: what's late, who's gone quiet, and what to do next.</span>}
              </div>
              <Button size="sm" variant="soft" onClick={() => ai.mutate()} loading={ai.isPending}>{summary ? "Refresh summary" : "Summarise with AI"}</Button>
            </CardBody>
          </Card>
          <Card>
            <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
              {(["open", "done", "all"] as const).map((k) => (
                <button key={k} onClick={() => setState(k)} className={cn("rounded-md px-3 py-1.5 text-sm", state === k ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}>{k === "open" ? "Not done" : k === "done" ? "Done" : "All"}</button>
              ))}
              {person && <Badge tone="primary">{people.data?.items.find((p) => p.id === person)?.name}<button onClick={() => setPerson("")} aria-label="Show everyone" className="ml-1">×</button></Badge>}
            </div>
            {list.isLoading ? <Spinner /> : !list.data?.items.length ? <Empty icon={ClipboardList} title={state === "done" ? "Nothing finished yet" : "Nothing assigned"} text={state === "open" ? "Use the form to give someone a task." : undefined} /> : (
              <ul className="divide-y">{list.data.items.map((t) => <DelegatedRow key={t.id} t={t} onEdit={() => setEditing(t)} onChange={refresh} />)}</ul>
            )}
          </Card>
        </div>
      </div>
      {editing && <EditDialog t={editing} people={people.data?.items || []} onClose={() => { setEditing(null); refresh(); }} />}
    </div>
  );
}

function AssignForm({ people, onDone }: { people: TeamPerson[]; onDone: () => void }) {
  const empty = { assignee_id: "", title: "", details: "", due_date: "", due_time: "", priority: "medium" as Priority, skill: "", estimate_hours: "" };
  const [f, setF] = useState(empty);
  const [error, setError] = useState("");
  const fit = useMutation({
    mutationFn: () => post<{ items: { id: string; name: string; score: number; why: string; away_on_due: boolean; fits: boolean }[] }>("/planning/recommend",
      { skill: f.skill.trim() || null, due_date: f.due_date || null, estimate_hours: f.estimate_hours ? +f.estimate_hours : null }),
    onError: (e) => setError((e as Error).message),
  });
  const chosen = people.find((p) => p.id === f.assignee_id);
  const send = useMutation({
    mutationFn: async (force: boolean) => post<{ task?: DelegatedTask; needs_confirm?: boolean; message?: string }>("/delegation",
      { ...f, title: f.title.trim(), details: f.details.trim(), due_date: f.due_date || null, due_time: f.due_date && f.due_time ? f.due_time : null, force,
        skill: f.skill.trim() || null, estimate_hours: f.estimate_hours ? +f.estimate_hours : null }),
    onSuccess: (r) => {
      if (r.needs_confirm) { if (confirm(r.message)) send.mutate(true); return; }
      toast.success(`Assigned to ${r.task?.assignee_name}. They've been notified.`); setF({ ...empty, assignee_id: f.assignee_id }); onDone();
    },
    onError: (e) => setError((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const submit = (e: FormEvent) => { e.preventDefault(); setError(""); if (!f.assignee_id) return setError("Choose who it's for."); if (f.title.trim().length < 2) return setError("Write what needs doing."); send.mutate(false); };
  return (
    <Card>
      <CardHeader title="Assign a task" icon={Send} />
      <CardBody>
        <form onSubmit={submit} className="space-y-4" noValidate>
          <Field label="To">
            <Select value={f.assignee_id} onChange={set("assignee_id")}>
              <option value="">Choose a person…</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.open} open{p.overloaded ? " · overloaded" : ""}{p.on_leave_today ? " · on leave today" : ""}</option>)}
            </Select>
          </Field>
          {chosen?.overloaded && <p className="rounded-lg bg-warning-soft px-3 py-2 text-xs">{chosen.name} already has {chosen.open} open tasks{chosen.overdue ? `, ${chosen.overdue} overdue` : ""}. Someone else may have more room.</p>}
          <Field label="Task"><Input value={f.title} onChange={set("title")} maxLength={120} placeholder="Fix payment retry bug" /></Field>
          <Field label="Details (optional)"><Input value={f.details} onChange={set("details")} maxLength={500} placeholder="See PR #482; needs to ship before Friday's release" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Due date"><Input type="date" value={f.due_date} onChange={set("due_date")} /></Field>
            <Field label="Time"><Input type="time" value={f.due_time} onChange={set("due_time")} disabled={!f.due_date} /></Field>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Priority"><Select value={f.priority} onChange={set("priority")}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select></Field>
            <Field label="Hours"><Input type="number" min={0.25} step={0.5} value={f.estimate_hours} onChange={set("estimate_hours")} placeholder="2" /></Field>
            <Field label="Skill"><Input value={f.skill} onChange={set("skill")} maxLength={40} placeholder="python" /></Field>
          </div>
          <div className="rounded-lg border border-dashed p-3">
            <Button type="button" size="sm" variant="soft" onClick={() => fit.mutate()} loading={fit.isPending}>Who fits best?</Button>
            <span className="ml-2 text-xs text-muted">By skill, free time and spare capacity until the due date.</span>
            {fit.data && (
              <ul className="mt-2 space-y-1">{fit.data.items.slice(0, 3).map((x) => (
                <li key={x.id}><button type="button" onClick={() => setF({ ...f, assignee_id: x.id })} className={`w-full rounded-md px-2 py-1.5 text-left text-xs hover:bg-surface-2 ${f.assignee_id === x.id ? "bg-primary-soft" : ""}`}>
                  <span className="font-medium">{x.name}</span> <span className="tabular-nums text-muted">· {x.score.toFixed(2)}</span>{x.away_on_due ? " · away on due date" : ""}
                  <div className="text-muted">{x.why}</div></button></li>))}</ul>
            )}
          </div>
          <ErrorText>{error}</ErrorText>
          <Button type="submit" className="w-full" loading={send.isPending}>Assign</Button>
        </form>
      </CardBody>
    </Card>
  );
}

function DelegatedRow({ t, onEdit, onChange }: { t: DelegatedTask; onEdit: () => void; onChange: () => void }) {
  const nudge = useMutation({ mutationFn: () => post(`/delegation/${t.id}/nudge`), onSuccess: () => { toast.success(`Reminded ${t.assignee_name}.`); onChange(); }, onError: (e) => toast.error((e as Error).message) });
  const remove = useMutation({ mutationFn: () => api(`/delegation/${t.id}`, { method: "DELETE" }), onSuccess: () => { toast.success("Task cancelled."); onChange(); }, onError: (e) => toast.error((e as Error).message) });
  const last = t.updates?.length ? t.updates[t.updates.length - 1] : null;
  const [label, tone] = STATUS[t.status];
  return (
    <li className="flex flex-wrap items-start gap-3 px-5 py-3">
      <Avatar name={t.assignee_name} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className={cn("font-medium", t.status === "done" && "text-muted line-through")}>{t.title}</span>
          <Badge tone={tone}>{label}</Badge>
          {t.overdue && <Badge tone="danger">Overdue</Badge>}
          {t.priority === "high" && t.status !== "done" && <Badge tone="warning">High</Badge>}
          {t.stale && t.status !== "done" && <Badge>No update for 3+ days</Badge>}
        </div>
        <div className="text-xs text-muted">{t.assignee_name}{t.due_date ? ` · due ${dayLabel(t.due_date)}${t.due_time ? `, ${timeLabel(t.due_time)}` : ""}` : " · no due date"} · last update {fmtDateTime(t.last_update_at)}</div>
        {last?.text && <div className="mt-1 text-sm">“{last.text}” <span className="text-xs text-muted">— {last.by}</span></div>}
      </div>
      <div className="flex gap-0.5">
        {t.status !== "done" && <Button variant="ghost" size="icon" title="Remind them" aria-label={`Remind ${t.assignee_name} about "${t.title}"`} onClick={() => nudge.mutate()} loading={nudge.isPending}><BellRing /></Button>}
        <Button variant="ghost" size="icon" title="Change" aria-label={`Change "${t.title}"`} onClick={onEdit}><Pencil /></Button>
        <Button variant="ghost" size="icon" title="Cancel task" aria-label={`Cancel "${t.title}"`} onClick={() => confirm(`Cancel "${t.title}"? ${t.assignee_name} will be told.`) && remove.mutate()}><Trash2 /></Button>
      </div>
    </li>
  );
}

function EditDialog({ t, people, onClose }: { t: DelegatedTask; people: TeamPerson[]; onClose: () => void }) {
  const [f, setF] = useState({ title: t.title, details: t.details, due_date: t.due_date || "", due_time: t.due_time || "", priority: t.priority, assignee_id: t.assignee_id, note: "" });
  const [error, setError] = useState("");
  const others = useMemo(() => people, [people]);
  const save = useMutation({
    mutationFn: () => patch(`/delegation/${t.id}`, {
      title: f.title.trim(), details: f.details.trim(), priority: f.priority, note: f.note.trim() || null,
      ...(f.due_date ? { due_date: f.due_date, due_time: f.due_time || null } : { clear_due: true }),
      ...(f.assignee_id !== t.assignee_id ? { assignee_id: f.assignee_id } : {}),
    }),
    onSuccess: () => { toast.success("Saved. They've been told."); onClose(); },
    onError: (e) => setError((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Change task" description={`Assigned to ${t.assignee_name}`}>
        <div className="space-y-4">
          <Field label="Task"><Input value={f.title} onChange={set("title")} maxLength={120} /></Field>
          <Field label="Details"><Input value={f.details} onChange={set("details")} maxLength={500} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Due date"><Input type="date" value={f.due_date} onChange={set("due_date")} /></Field>
            <Field label="Time"><Input type="time" value={f.due_time} onChange={set("due_time")} disabled={!f.due_date} /></Field>
            <Field label="Priority"><Select value={f.priority} onChange={set("priority")}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select></Field>
            <Field label="Assigned to"><Select value={f.assignee_id} onChange={set("assignee_id")}>{others.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          </div>
          <Field label="Message to them (optional)"><Input value={f.note} onChange={set("note")} maxLength={300} placeholder="Moved to Monday because of the release" /></Field>
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={() => save.mutate()} loading={save.isPending}>Save</Button></div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
