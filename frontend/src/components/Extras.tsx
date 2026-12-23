// Phase 19: weekly summary, draft reply, meeting notes to tasks, GitHub PR link, what-if, voice input.
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CalendarRange, Copy, GitPullRequest, Mic, MicOff, NotebookPen, PenLine, Shuffle, Sparkles } from "lucide-react";
import { get, post, put } from "@/lib/api";
import type { Task } from "@/lib/types";
import { Badge, Button, Card, CardBody, CardHeader, Dialog, DialogContent, ErrorText, Field, Input, Select } from "./ui";

/* ---------------------------------------------------------------- weekly summary */

interface Summary { summary: string; tips: string[]; source: "rules" | "ai"; facts: Record<string, number | string[] | null> }

export function WeeklySummaryCard() {
  const [useAi, setUseAi] = useState(false);
  const q = useQuery({ queryKey: ["weekly-summary", useAi], queryFn: () => get<Summary>(`/ai/weekly-summary${useAi ? "?use_ai=true" : ""}`), staleTime: 5 * 60_000 });
  return (
    <Card>
      <CardHeader title="Your week" icon={CalendarRange} description="Counted from your tasks, timesheet and plan."
        action={<Button size="sm" variant="outline" loading={useAi && q.isFetching} onClick={() => (useAi ? q.refetch() : setUseAi(true))}><Sparkles />{useAi ? "Reword again" : "Reword with AI"}</Button>} />
      <CardBody className="space-y-3 text-sm">
        {q.isLoading ? <p className="text-muted">Counting…</p> : q.data ? (<>
          <p>{q.data.summary}</p>
          {q.data.tips.length > 0 && <ul className="list-disc space-y-1 pl-5 text-muted">{q.data.tips.map((t) => <li key={t}>{t}</li>)}</ul>}
          {useAi && q.data.source === "rules" && <p className="text-xs text-muted">The AI isn't available right now, so this is the plain summary.</p>}
        </>) : <p className="text-danger">{(q.error as Error)?.message}</p>}
      </CardBody>
    </Card>
  );
}

/* ---------------------------------------------------------------- draft reply */

async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); toast.success("Copied. Paste it into your mail app."); }
  catch { toast.error("Couldn't copy. Select the text and copy it."); }
}

export function DraftReplyButton({ emailId, subject }: { emailId: string; subject: string }) {
  const [open, setOpen] = useState(false);
  const [tone, setTone] = useState("professional");
  const [points, setPoints] = useState("");
  const make = useMutation({ mutationFn: () => post<{ text: string; subject: string; source: string }>(`/emails/${emailId}/draft-reply`, { tone, points }) });
  return (<>
    <Button size="sm" variant="ghost" onClick={() => setOpen(true)}><PenLine />Draft reply</Button>
    {open && (
      <Dialog open onOpenChange={(o) => { if (!o) { setOpen(false); make.reset(); } }}>
        <DialogContent title="Draft a reply" description={`To "${subject}". It's only a draft: CommitmentOS never sends mail.`} className="max-w-xl">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-[10rem_1fr]">
              <Field label="Tone"><Select value={tone} onChange={(e) => setTone(e.target.value)}><option value="professional">Professional</option><option value="friendly">Friendly</option><option value="short">Short</option></Select></Field>
              <Field label="What do you want to say? (optional)"><Input value={points} onChange={(e) => setPoints(e.target.value)} maxLength={600} placeholder="e.g. I'll send it on Thursday" /></Field>
            </div>
            <Button onClick={() => make.mutate()} loading={make.isPending}><Sparkles />{make.data ? "Draft again" : "Draft it"}</Button>
            <ErrorText>{make.error ? (make.error as Error).message : ""}</ErrorText>
            {make.data && (
              <div className="space-y-2">
                <div className="text-xs text-muted">{make.data.subject} · {make.data.source === "ai" ? "written by AI, check it before sending" : "template (AI not available)"}</div>
                <textarea readOnly value={make.data.text} rows={8} aria-label="Draft reply" className="w-full rounded-lg border bg-surface-2 p-3 text-sm" />
                <Button variant="outline" onClick={() => copy(make.data!.text)}><Copy />Copy</Button>
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    )}
  </>);
}

/* ---------------------------------------------------------------- meeting notes to tasks */

interface NoteItem { title: string; priority: "low" | "medium" | "high"; due_date: string | null }

export function MeetingNotesButton() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [items, setItems] = useState<(NoteItem & { pick: boolean })[] | null>(null);
  const [source, setSource] = useState("");
  const read = useMutation({
    mutationFn: () => post<{ items: NoteItem[]; source: string }>("/ai/meeting-notes", { title: title.trim() || "Meeting", notes }),
    onSuccess: (r) => { setItems(r.items.map((i) => ({ ...i, pick: true }))); setSource(r.source); },
  });
  const save = useMutation({
    mutationFn: async () => {
      const chosen = (items || []).filter((i) => i.pick && i.title.trim());
      for (const i of chosen) await post("/tasks", { title: i.title.trim().slice(0, 120), priority: i.priority, due_date: i.due_date || null, details: `From meeting notes: ${title.trim() || "Meeting"}` });
      return chosen.length;
    },
    onSuccess: (n) => { qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); toast.success(`Added ${n} task${n === 1 ? "" : "s"}.`); close(); },
    onError: (e) => toast.error((e as Error).message),
  });
  const close = () => { setOpen(false); setItems(null); setNotes(""); setTitle(""); read.reset(); };
  const upd = (i: number, k: Partial<NoteItem & { pick: boolean }>) => setItems(items!.map((x, j) => (j === i ? { ...x, ...k } : x)));
  return (<>
    <Button variant="outline" onClick={() => setOpen(true)}><NotebookPen />From meeting notes</Button>
    {open && (
      <Dialog open onOpenChange={(o) => !o && close()}>
        <DialogContent title="Tasks from meeting notes" description="Paste your notes. You choose what to add; nothing is saved until then." className="max-w-2xl">
          {!items ? (
            <div className="space-y-4">
              <Field label="Meeting"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} placeholder="Sprint planning" /></Field>
              <div className="space-y-1.5">
                <label htmlFor="mn-notes" className="text-sm font-medium">Notes</label>
                <textarea id="mn-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={8} maxLength={8000} className="w-full rounded-lg border bg-surface p-3 text-sm" placeholder={"- I'll send the API spec by Friday\n- Ravi to fix the login bug"} />
              </div>
              <ErrorText>{read.error ? (read.error as Error).message : ""}</ErrorText>
              <div className="flex justify-end gap-2"><Button variant="outline" onClick={close}>Cancel</Button><Button onClick={() => read.mutate()} loading={read.isPending} disabled={notes.trim().length < 10}><Sparkles />Find my tasks</Button></div>
            </div>
          ) : (
            <div className="space-y-4">
              <p className="text-xs text-muted">{source === "ai" ? "Found by AI. Check them." : "The AI isn't available, so these are lines that look like actions."}</p>
              {items.length ? <ul className="divide-y rounded-lg border">{items.map((it, i) => (
                <li key={i} className="flex flex-wrap items-center gap-2 p-2.5">
                  <input type="checkbox" checked={it.pick} onChange={(e) => upd(i, { pick: e.target.checked })} aria-label={`Add ${it.title}`} className="size-4" />
                  <Input value={it.title} onChange={(e) => upd(i, { title: e.target.value })} aria-label="Task title" className="min-w-0 flex-1 basis-48" maxLength={120} />
                  <Select value={it.priority} onChange={(e) => upd(i, { priority: e.target.value as NoteItem["priority"] })} aria-label="Priority" className="w-32"><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></Select>
                  <Input type="date" value={it.due_date || ""} onChange={(e) => upd(i, { due_date: e.target.value || null })} aria-label="Due date" className="w-40" />
                </li>))}</ul> : <p className="text-sm">No action items found in these notes.</p>}
              <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setItems(null)}>Back</Button>
                <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!items.some((i) => i.pick)}>Add {items.filter((i) => i.pick).length} to My tasks</Button></div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    )}
  </>);
}

/* ---------------------------------------------------------------- GitHub pull request */

export function PrLinkField({ task, onSaved }: { task: Task; onSaved?: () => void }) {
  const [url, setUrl] = useState(task.github_pr?.url || "");
  const save = useMutation({
    mutationFn: (u: string) => put<Task>(`/tasks/${task.id}/github-pr`, { url: u || null }),
    onSuccess: () => { toast.success("Saved."); onSaved?.(); }, onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="space-y-1.5">
      <label htmlFor={`pr-${task.id}`} className="flex items-center gap-1.5 text-sm font-medium"><GitPullRequest className="size-4" />GitHub pull request (optional)</label>
      <div className="flex gap-2">
        <Input id={`pr-${task.id}`} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/owner/repo/pull/12" />
        <Button type="button" variant="outline" onClick={() => save.mutate(url.trim())} loading={save.isPending} disabled={url.trim() === (task.github_pr?.url || "")}>Save</Button>
      </div>
    </div>
  );
}

export function PrBadge({ pr }: { pr?: Task["github_pr"] }) {
  if (!pr) return null;
  return <a href={pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline" title={`${pr.repo} #${pr.number}`}><GitPullRequest className="size-3" />PR #{pr.number}</a>;
}

/* ---------------------------------------------------------------- what if this moved? */

interface WhatIf { task: { title: string; hours: number }; from: Side; to: Side; verdict: string; note: string }
interface Side { name: string; load_before: number | null; load_after: number | null; overloaded_after: boolean }
const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);

export function WhatIfCard({ people }: { people: { id: string; name: string }[] }) {
  const tasks = useQuery({ queryKey: ["delegation", "open"], queryFn: () => get<{ items: { id: string; title: string; assignee_id: string; assignee_name: string }[] }>("/delegation?state=open") });
  const [taskId, setTaskId] = useState("");
  const [to, setTo] = useState("");
  const run = useMutation({ mutationFn: () => post<WhatIf>("/planning/what-if", { task_id: taskId, to_user_id: to }) });
  const t = tasks.data?.items.find((x) => x.id === taskId);
  return (
    <Card>
      <CardHeader title="What if this task moved?" icon={Shuffle} description="See how two people's load would change before you move anything. Uses the tasks you gave out." />
      <CardBody className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <Field label="Task"><Select value={taskId} onChange={(e) => { setTaskId(e.target.value); run.reset(); }}><option value="">Pick a task…</option>{tasks.data?.items.map((x) => <option key={x.id} value={x.id}>{x.title} ({x.assignee_name})</option>)}</Select></Field>
          <Field label="Move to"><Select value={to} onChange={(e) => { setTo(e.target.value); run.reset(); }}><option value="">Pick a person…</option>{people.filter((p) => p.id !== t?.assignee_id).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Button onClick={() => run.mutate()} disabled={!taskId || !to} loading={run.isPending}>Show</Button>
        </div>
        <ErrorText>{run.error ? (run.error as Error).message : ""}</ErrorText>
        {run.data && (
          <div className="space-y-2 text-sm">
            <div className="grid gap-2 sm:grid-cols-2">{[run.data.from, run.data.to].map((s) => (
              <div key={s.name} className="rounded-lg border p-3"><div className="font-medium">{s.name}</div>
                <div className="tabular-nums">{pct(s.load_before)} → <span className={s.overloaded_after ? "font-semibold text-danger" : "font-semibold"}>{pct(s.load_after)}</span></div></div>))}</div>
            <p>{run.data.verdict} <span className="text-muted">({run.data.task.hours} h of work.) {run.data.note}</span></p>
          </div>
        )}
      </CardBody>
    </Card>
  );
}

/* ---------------------------------------------------------------- voice input */

type Rec = { lang: string; interimResults: boolean; onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void; onend: () => void; onerror: () => void; start: () => void; stop: () => void };

export function VoiceButton({ onText }: { onText: (t: string) => void }) {
  const Ctor = (window as unknown as { SpeechRecognition?: new () => Rec; webkitSpeechRecognition?: new () => Rec }).SpeechRecognition
    || (window as unknown as { webkitSpeechRecognition?: new () => Rec }).webkitSpeechRecognition;
  const [on, setOn] = useState(false);
  const rec = useRef<Rec | null>(null);
  useEffect(() => () => rec.current?.stop(), []);
  if (!Ctor) return null; // browser can't do it (e.g. Firefox): no button
  const toggle = () => {
    if (on) { rec.current?.stop(); return; }
    const r = new Ctor();
    r.lang = document.documentElement.lang === "ta" ? "ta-IN" : document.documentElement.lang === "hi" ? "hi-IN" : "en-IN";
    r.interimResults = false;
    r.onresult = (e) => onText(Array.from(e.results).map((x) => x[0].transcript).join(" ").trim());
    r.onend = () => setOn(false);
    r.onerror = () => { setOn(false); toast.error("Couldn't hear that. Check microphone access and try again."); };
    rec.current = r; setOn(true); r.start();
  };
  return (
    <Button type="button" variant="outline" size="icon" onClick={toggle} aria-pressed={on} aria-label={on ? "Stop listening" : "Say the task"} title="Speak the title">
      {on ? <MicOff className="text-danger" /> : <Mic />}
    </Button>
  );
}

export function BurnoutBadge({ b }: { b?: { flag: boolean; reason: string | null } | null }) {
  return b?.flag ? <span title={b.reason || ""}><Badge tone="danger">Burnout risk</Badge></span> : null;
}
