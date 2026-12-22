import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CalendarX, Check, Circle, ExternalLink, Mail, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, get, patch, post } from "@/lib/api";
import type { GmailStatus, Priority, Task, TaskKind } from "@/lib/types";
import { cn, dayLabel, timeLabel } from "@/lib/utils";
import { Badge, Button, Dialog, DialogContent, ErrorText, Field, Input, Select, type Tone } from "./ui";

export const KIND_LABEL: Record<TaskKind, string> = { task: "Task", meeting: "Meeting", deadline: "Deadline", follow_up: "Follow up", review: "Review", leave: "Leave" };
export const PRIORITY_TONE: Record<Priority, Tone> = { high: "danger", medium: "warning", low: "neutral" };
export const PRIORITY_DOT: Record<Priority, string> = { high: "bg-danger", medium: "bg-warning", low: "bg-muted/60" };

export function useTaskActions() {
  const qc = useQueryClient();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); qc.invalidateQueries({ queryKey: ["emails"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); };
  const toggle = useMutation({
    mutationFn: (t: Task) => patch<Task>(`/tasks/${t.id}`, { status: t.status === "open" ? "done" : "open" }),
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
  const done = t.status === "done";
  return (
    <li className="group flex items-start gap-3 px-5 py-3">
      <button onClick={() => toggle.mutate(t)} disabled={toggle.isPending} aria-label={done ? `Mark "${t.title}" as not done` : `Mark "${t.title}" as done`}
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
          {t.in_google_calendar && (t.calendar_link
            ? <a href={t.calendar_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">In Google Calendar<ExternalLink className="size-3" /></a>
            : <span className="text-primary">In Google Calendar</span>)}
          {t.in_google_calendar && !!t.calendar_conflicts?.length && <Badge tone="warning">Clashes with {t.calendar_conflicts[0].title}</Badge>}
          {t.source === "gmail" && !compact && <span className="inline-flex items-center gap-1" title={t.email_subject || ""}><Mail className="size-3" />{t.email_from ? `From ${t.email_from}` : "From email"}{t.email_subject ? `: ${t.email_subject}` : ""}</span>}
        </div>
      </div>
      {onEdit && (
        <div className="flex gap-0.5 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-within:opacity-100">
          {googleOn && t.due_date && !done && (t.in_google_calendar
            ? <Button variant="ghost" size="icon" onClick={() => fromGoogle.mutate(t)} loading={fromGoogle.isPending} aria-label={`Remove "${t.title}" from Google Calendar`} title="Remove from Google Calendar"><CalendarX /></Button>
            : <Button variant="ghost" size="icon" onClick={() => toGoogle.mutate(t)} loading={toGoogle.isPending} aria-label={`Add "${t.title}" to Google Calendar`} title="Add to Google Calendar"><CalendarPlus /></Button>)}
          <Button variant="ghost" size="icon" onClick={() => onEdit(t)} aria-label={`Edit "${t.title}"`}><Pencil /></Button>
          <Button variant="ghost" size="icon" onClick={() => confirm(`Remove "${t.title}"?`) && remove.mutate(t)} aria-label={`Remove "${t.title}"`}><Trash2 /></Button>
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
          <Field label="Title"><Input value={f.title} onChange={set("title")} maxLength={120} autoFocus /></Field>
          <Field label="Details (optional)"><Input value={f.details} onChange={set("details")} maxLength={500} /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Due date (optional)"><Input type="date" value={f.due_date} onChange={set("due_date")} /></Field>
            <Field label="Time (optional)"><Input type="time" value={f.due_time} onChange={set("due_time")} disabled={!f.due_date} /></Field>
            <Field label="Type"><Select value={f.kind} onChange={set("kind")}>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
            <Field label="Priority"><Select value={f.priority} onChange={set("priority")}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select></Field>
          </div>
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button type="submit" loading={save.isPending}>{task ? "Save" : "Add task"}</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
