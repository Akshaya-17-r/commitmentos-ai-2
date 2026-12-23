import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CalendarX, Check, Circle, ExternalLink, Mail, MessageSquarePlus, Pencil, Trash2, UserRound } from "lucide-react";
import { toast } from "sonner";
import { api, get, patch, post } from "@/lib/api";
import type { GmailStatus, Priority, Task, TaskKind } from "@/lib/types";
import { cn, dayLabel, timeLabel } from "@/lib/utils";
import { PrBadge, PrLinkField, VoiceButton } from "./Extras";
import { Badge, Button, Dialog, DialogContent, ErrorText, Field, Input, Select, type Tone } from "./ui";

export const KIND_LABEL: Record<TaskKind, string> = { task: "Task", meeting: "Meeting", deadline: "Deadline", follow_up: "Follow up", review: "Review", leave: "Leave" };
export const PRIORITY_TONE: Record<Priority, Tone> = { high: "danger", medium: "warning", low: "neutral" };
export const PRIORITY_DOT: Record<Priority, string> = { high: "bg-danger", medium: "bg-warning", low: "bg-muted/60" };

export function useTaskActions() {
  const qc = useQueryClient();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); qc.invalidateQueries({ queryKey: ["emails"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); };
  const toggle = useMutation({
    mutationFn: (t: Task) => patch<Task>(`/tasks/${t.id}`, { status: t.status !== "done" ? "done" : "open" }),
    onSuccess: (t) => { refresh(); if (t.status === "done") toast.success("Marked done."); },
    onError: (e) => toast.error((e as Error).message),
  });
  const remove = useMutation({
    mutationFn: (t: Task) => api(`/tasks/${t.id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success("Task removed."); },
    onError: (e) => toast.error((e as Error).message),
  });
  const toGoogle = useMutation({
    mutationFn: async (t: Task) => {
      type R = { added?: boolean; updated?: boolean; conflicts: { title: string; start_time: string | null; end_time: string | null }[] };
      let r = await post<R>(`/tasks/${t.id}/calendar`, {});
      if (!r.added && !r.updated && r.conflicts.length) {
        const list = r.conflicts.map((c) => `• ${c.title} (${timeLabel(c.start_time)}–${timeLabel(c.end_time)})`).join("\n");
        if (!confirm(`"${t.title}" clashes with:\n${list}\n\nAdd it to Google Calendar anyway?`)) return null;
        r = await post<R>(`/tasks/${t.id}/calendar`, { force: true });
      }
      return r;
    },
    onSuccess: (r) => { refresh(); qc.invalidateQueries({ queryKey: ["calendar"] }); if (r) toast.success("Added to Google Calendar."); },
    onError: (e) => toast.error((e as Error).message),
  });
  const fromGoogle = useMutation({
    mutationFn: (t: Task) => api(`/tasks/${t.id}/calendar`, { method: "DELETE" }),
    onSuccess: () => { refresh(); qc.invalidateQueries({ queryKey: ["calendar"] }); toast.success("Removed from Google Calendar."); },
    onError: (e) => toast.error((e as Error).message),
  });
  return { toggle, remove, refresh, toGoogle, fromGoogle };
}

export function TaskRow({ t, today, onEdit, compact, googleOn }: { t: Task; today?: string; onEdit?: (t: Task) => void; compact?: boolean; googleOn?: boolean }) {
  const { toggle, remove, toGoogle, fromGoogle } = useTaskActions();
  const gs = useQuery({ queryKey: ["gmail-status"], queryFn: () => get<GmailStatus>("/gmail/status"), staleTime: 60_000, enabled: googleOn === undefined && !!onEdit });
  googleOn = googleOn ?? gs.data?.calendar_connected;
  const assigned = t.source === "assigned" && !!t.assigned_by_name;
  const fromJira = t.source === "jira";
  const [updating, setUpdating] = useState(false);
  const last = t.updates?.length ? t.updates[t.updates.length - 1] : null;
  const done = t.status === "done";
  return (
    <li className="group flex items-start gap-3 px-5 py-3">
      <button onClick={() => toggle.mutate(t)} disabled={toggle.isPending || fromJira} title={fromJira ? "Change this in Jira" : undefined} aria-label={fromJira ? `${t.title}: change it in Jira` : done ? `Mark "${t.title}" as not done` : `Mark "${t.title}" as done`}
        className={cn("mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border-2 transition-colors", done ? "border-success bg-success text-white" : "border-border hover:border-primary")}>
        {done ? <Check className="size-3" /> : <Circle className="size-0" />}
      </button>
      <div className="min-w-0 flex-1">
        <div className={cn("text-sm font-medium", done && "text-muted line-through")}>{t.title}</div>
        {!compact && t.details && <div className="mt-0.5 text-sm text-muted">{t.details}</div>}
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span className={cn(t.overdue && "font-medium text-danger")}>{t.overdue ? "Overdue · " : ""}{dayLabel(t.due_date, today)}{t.due_time ? `, ${timeLabel(t.due_time)}` : ""}</span>
          {t.kind !== "task" && <Badge>{KIND_LABEL[t.kind]}</Badge>}
          {!done && t.priority !== "medium" && <Badge tone={PRIORITY_TONE[t.priority]}>{t.priority === "high" ? "High priority" : "Low priority"}</Badge>}
          {assigned && <span className="inline-flex items-center gap-1"><UserRound className="size-3" />From {t.assigned_by_name}</span>}
          {t.source === "project" && (t as Task & { project_name?: string }).project_name && <Link to={`/projects/${(t as Task & { project_id?: string }).project_id}`} className="inline-flex items-center gap-1 text-primary hover:underline">Project · {(t as Task & { project_name?: string }).project_name}</Link>}
          {(t as Task & { chat?: { source: string; from: string | null; where: string | null; link: string | null } }).chat && (() => {
            const c = (t as Task & { chat: { source: string; from: string | null; where: string | null; link: string | null } }).chat;
            const label = `From ${c.from || "a colleague"} on ${c.source}${c.where ? ` · ${c.where}` : ""}`;
            return c.link ? <a href={c.link} target="_blank" rel="noreferrer" className="text-primary hover:underline">{label}</a> : <span>{label}</span>;
          })()}
          {t.source === "automation" && <span>From {(t as Task & { automation?: string }).automation || "an automation"}</span>}
          <PrBadge pr={t.github_pr} />
          {fromJira && t.jira_url && <a href={t.jira_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded bg-info-soft px-1.5 py-0.5 font-medium text-info hover:underline">Jira · {t.jira_status}<ExternalLink className="size-3" /></a>}
          {t.status === "in_progress" && !fromJira && <Badge tone="info">In progress</Badge>}
          {t.status === "blocked" && <Badge tone="danger">Blocked</Badge>}
          {t.in_google_calendar && (t.calendar_link
            ? <a href={t.calendar_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">In Google Calendar<ExternalLink className="size-3" /></a>
            : <span className="text-primary">In Google Calendar</span>)}
          {t.in_google_calendar && !!t.calendar_conflicts?.length && <Badge tone="warning">Clashes with {t.calendar_conflicts[0].title}</Badge>}
          {t.source === "gmail" && !compact && <span className="inline-flex items-center gap-1" title={t.email_subject || ""}><Mail className="size-3" />{t.email_from ? `From ${t.email_from}` : "From email"}{t.email_subject ? `: ${t.email_subject}` : ""}</span>}
        </div>
        {!compact && last?.text && <div className="mt-1 text-xs text-muted">Latest update{last.by ? ` from ${last.by}` : ""}: “{last.text}”</div>}
      </div>
      {updating && <UpdateDialog t={t} onClose={() => setUpdating(false)} />}
      {onEdit && (
        <div className="flex gap-0.5 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-within:opacity-100">
          {googleOn && t.due_date && !done && (t.in_google_calendar
            ? <Button variant="ghost" size="icon" onClick={() => fromGoogle.mutate(t)} loading={fromGoogle.isPending} aria-label={`Remove "${t.title}" from Google Calendar`} title="Remove from Google Calendar"><CalendarX /></Button>
            : <Button variant="ghost" size="icon" onClick={() => toGoogle.mutate(t)} loading={toGoogle.isPending} aria-label={`Add "${t.title}" to Google Calendar`} title="Add to Google Calendar"><CalendarPlus /></Button>)}
          {fromJira || t.source === "project" ? null : assigned ? (
            <Button variant="ghost" size="icon" onClick={() => setUpdating(true)} aria-label={`Add an update on "${t.title}"`} title="Add an update"><MessageSquarePlus /></Button>
          ) : (<>
            <Button variant="ghost" size="icon" onClick={() => onEdit(t)} aria-label={`Edit "${t.title}"`}><Pencil /></Button>
            <Button variant="ghost" size="icon" onClick={() => confirm(`Remove "${t.title}"?`) && remove.mutate(t)} aria-label={`Remove "${t.title}"`}><Trash2 /></Button>
          </>)}
        </div>
      )}
    </li>
  );
}

export function TaskDialog({ task, defaultDate, onClose }: { task: Task | null; defaultDate?: string; onClose: () => void }) {
  const { refresh } = useTaskActions();
  const [f, setF] = useState({
    title: task?.title || "", details: task?.details || "", kind: (task?.kind || "task") as TaskKind, priority: (task?.priority || "medium") as Priority,
    due_date: task?.due_date || defaultDate || "", due_time: task?.due_time || "",
  });
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () => {
      const body = { title: f.title.trim(), details: f.details.trim(), kind: f.kind, priority: f.priority, due_time: f.due_date && f.due_time ? f.due_time : null };
      if (task) return patch<Task>(`/tasks/${task.id}`, f.due_date ? { ...body, due_date: f.due_date } : { ...body, clear_due: true });
      return post<Task>("/tasks", { ...body, due_date: f.due_date || null });
    },
    onSuccess: () => { refresh(); toast.success(task ? "Task updated." : "Task added."); onClose(); },
    onError: (e) => setError((e as Error).message),
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const submit = (e: FormEvent) => { e.preventDefault(); setError(""); if (!f.title.trim()) return setError("Give the task a title."); save.mutate(); };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={task ? "Edit task" : "Add task"} description={task?.email_subject ? `Found in the email "${task.email_subject}"` : undefined}>
        <form onSubmit={submit} className="space-y-4" noValidate>
          <div className="flex items-end gap-2"><Field label="Title" className="flex-1"><Input value={f.title} onChange={set("title")} maxLength={120} autoFocus /></Field>
            <VoiceButton onText={(said) => setF((x) => ({ ...x, title: ((x.title ? x.title + " " : "") + said).slice(0, 120) }))} /></div>
          <Field label="Details (optional)"><Input value={f.details} onChange={set("details")} maxLength={500} /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Due date (optional)"><Input type="date" value={f.due_date} onChange={set("due_date")} /></Field>
            <Field label="Time (optional)"><Input type="time" value={f.due_time} onChange={set("due_time")} disabled={!f.due_date} /></Field>
            <Field label="Type"><Select value={f.kind} onChange={set("kind")}>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
            <Field label="Priority"><Select value={f.priority} onChange={set("priority")}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select></Field>
          </div>
          {task && <PrLinkField task={task} onSaved={refresh} />}
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button type="submit" loading={save.isPending}>{task ? "Save" : "Add task"}</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const STATES: [Task["status"], string][] = [["open", "Not started"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];

export function UpdateDialog({ t, onClose }: { t: Task; onClose: () => void }) {
  const { refresh } = useTaskActions();
  const [status, setStatus] = useState<Task["status"]>(t.status);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () => patch<Task>(`/tasks/${t.id}`, { status, note: note.trim() || null }),
    onSuccess: () => { refresh(); toast.success(`Update sent to ${t.assigned_by_name}.`); onClose(); },
    onError: (e) => setError((e as Error).message),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Add an update" description={`“${t.title}”, assigned by ${t.assigned_by_name}. They'll see this.`}>
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Status">
            {STATES.map(([k, l]) => (
              <button key={k} role="radio" aria-checked={status === k} onClick={() => setStatus(k)}
                className={cn("rounded-lg border px-3 py-2 text-sm", status === k ? "border-primary bg-primary-soft font-medium text-primary" : "hover:bg-surface-2")}>{l}</button>
            ))}
          </div>
          <Field label={status === "blocked" ? "What's blocking it?" : "Note (optional)"}><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} autoFocus placeholder={status === "blocked" ? "Waiting for staging access" : "Half done, PR up for review"} /></Field>
          {!!t.updates?.length && (
            <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg bg-surface-2 p-3 text-xs">
              {t.updates.slice().reverse().map((u, i) => <div key={i}><span className="text-muted">{new Date(u.at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })} · {u.by}:</span> {u.status ? `${STATES.find((s) => s[0] === u.status)?.[1]}. ` : ""}{u.text}</div>)}
            </div>
          )}
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button onClick={() => { setError(""); if (status === "blocked" && note.trim().length < 2) return setError("Say what is blocking it."); if (status === t.status && !note.trim()) return setError("Change the status or write a note."); save.mutate(); }} loading={save.isPending}>Send update</Button></div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
