import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Inbox, Palmtree, Send, X } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Leave, LeaveType } from "@/lib/types";
import { cn, fmtDate, fmtDateTime } from "@/lib/utils";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Dialog, DialogContent, Empty, ErrorText, Field, Input, PageHeader, Select, Spinner, type Tone } from "@/components/ui";

const TYPES: [LeaveType, string][] = [["casual", "Casual leave"], ["sick", "Sick leave"], ["earned", "Earned leave"], ["wfh", "Working from home"], ["comp_off", "Comp off"], ["unpaid", "Unpaid leave"], ["other", "Other"]];
const STATUS_TONE: Record<Leave["status"], Tone> = { pending: "warning", approved: "success", rejected: "danger", cancelled: "neutral" };
const STATUS_LABEL: Record<Leave["status"], string> = { pending: "Waiting for approval", approved: "Approved", rejected: "Declined", cancelled: "Cancelled" };

function range(l: { start_date: string; end_date: string; half_day: boolean }) {
  const s = fmtDate(l.start_date);
  return l.start_date === l.end_date ? `${s}${l.half_day ? " (half day)" : ""}` : `${s} – ${fmtDate(l.end_date)}`;
}

export default function LeavePage() {
  const { user } = useAuth();
  const approver = user?.role !== "employee";
  const [tab, setTab] = useState<"mine" | "approvals" | "team">("mine");
  const approvals = useQuery({ queryKey: ["leaves", "approvals"], queryFn: () => get<{ items: Leave[] }>("/leaves?view=approvals"), enabled: approver, refetchInterval: 60_000 });
  const pending = approvals.data?.items.length || 0;
  return (
    <div>
      <PageHeader title="Leave" description="Apply for leave, follow your requests, and see who's away." />
      <div className="mb-4 flex flex-wrap gap-1 rounded-lg border bg-surface p-1" role="tablist">
        {([["mine", "My leave"], ...(approver ? [["approvals", `To approve${pending ? ` (${pending})` : ""}`]] : []), ["team", "Who's away"]] as [typeof tab, string][]).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}>{l}</button>
        ))}
      </div>
      {tab === "mine" && <MyLeave />}
      {tab === "approvals" && <Approvals items={approvals.data?.items} loading={approvals.isLoading} />}
      {tab === "team" && <TeamLeave />}
    </div>
  );
}

function MyLeave() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["leaves", "mine"], queryFn: () => get<{ items: Leave[]; taken: { type: string; label: string; days: number }[]; approver: string | null }>("/leaves?view=mine") });
  const [f, setF] = useState({ type: "casual" as LeaveType, start_date: "", end_date: "", half_day: false, reason: "" });
  const [error, setError] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["leaves"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };
  const apply = useMutation({
    mutationFn: () => post<Leave>("/leaves", { ...f, end_date: f.half_day ? f.start_date : f.end_date || f.start_date, reason: f.reason.trim() }),
    onSuccess: (l) => { refresh(); setF({ type: "casual", start_date: "", end_date: "", half_day: false, reason: "" }); toast.success(`Sent to ${l.approver_name || "your approver"}: ${l.days} working day${l.days === 1 ? "" : "s"}.`); },
    onError: (e) => setError((e as Error).message),
  });
  const cancel = useMutation({ mutationFn: (id: string) => post(`/leaves/${id}/cancel`), onSuccess: () => { refresh(); toast.success("Leave cancelled."); }, onError: (e) => toast.error((e as Error).message) });
  const submit = (e: FormEvent) => {
    e.preventDefault(); setError("");
    if (!f.start_date) return setError("Pick the first day.");
    if (f.reason.trim().length < 2) return setError("Add a short reason.");
    apply.mutate();
  };
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.type === "checkbox" ? (e.target as HTMLInputElement).checked : e.target.value });
  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <Card className="lg:col-span-2">
        <CardHeader title="Apply for leave" description={q.data?.approver ? `Goes to ${q.data.approver} for approval.` : undefined} icon={Send} />
        <CardBody>
          <form onSubmit={submit} className="space-y-4" noValidate>
            <Field label="Type"><Select value={f.type} onChange={set("type")}>{TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="From"><Input type="date" value={f.start_date} onChange={set("start_date")} /></Field>
              <Field label="To"><Input type="date" value={f.half_day ? f.start_date : f.end_date} min={f.start_date} onChange={set("end_date")} disabled={f.half_day} /></Field>
            </div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.half_day} onChange={set("half_day")} className="accent-[var(--color-primary)]" />Half day</label>
            <Field label="Reason" hint="Your approver sees this. Teammates only see that you're away."><Input value={f.reason} onChange={set("reason")} maxLength={300} placeholder="Family function" /></Field>
            <ErrorText>{error}</ErrorText>
            <Button type="submit" loading={apply.isPending} className="w-full">Send request</Button>
            <p className="text-xs text-muted">Weekends and holidays aren't counted.</p>
          </form>
        </CardBody>
      </Card>
      <div className="space-y-6 lg:col-span-3">
        {!!q.data?.taken.length && (
          <Card className="flex flex-wrap gap-6 px-5 py-4">
            {q.data.taken.map((t) => <div key={t.type}><div className="text-xl font-semibold tabular-nums">{t.days}</div><div className="text-xs text-muted">{t.label} taken this year</div></div>)}
          </Card>
        )}
        <Card>
          <CardHeader title="My requests" icon={Palmtree} />
          {q.isLoading ? <Spinner /> : !q.data?.items.length ? <Empty icon={Palmtree} title="No leave yet" /> : (
            <ul className="divide-y">
              {q.data.items.map((l) => (
                <li key={l.id} className="flex flex-wrap items-start gap-3 px-5 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{l.type_label}</span><Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>{l.in_google_calendar && <Badge tone="info">In Google Calendar</Badge>}</div>
                    <div className="text-sm">{range(l)} · {l.days} day{l.days === 1 ? "" : "s"}</div>
                    <div className="text-xs text-muted">{l.reason}{l.decided_by_name ? ` · ${l.status === "approved" ? "Approved" : "Declined"} by ${l.decided_by_name} ${fmtDateTime(l.decided_at)}` : l.status === "pending" && l.approver_name ? ` · with ${l.approver_name}` : ""}</div>
                    {l.note && <div className="mt-1 text-xs">“{l.note}”</div>}
                  </div>
                  {(l.status === "pending" || l.status === "approved") && (
                    <Button size="sm" variant="ghost" loading={cancel.isPending && cancel.variables === l.id} onClick={() => confirm("Cancel this leave?") && cancel.mutate(l.id)}>Cancel</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export function Approvals({ items, loading }: { items?: Leave[]; loading: boolean }) {
  const qc = useQueryClient();
  const [declining, setDeclining] = useState<Leave | null>(null);
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: ({ id, approve, note }: { id: string; approve: boolean; note?: string }) => post(`/leaves/${id}/decide`, { approve, note: note || "" }),
    onSuccess: (_, v) => { qc.invalidateQueries({ queryKey: ["leaves"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); setDeclining(null); setNote(""); toast.success(v.approve ? "Approved." : "Declined."); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (loading) return <Spinner />;
  return (
    <Card>
      <CardHeader title="Waiting for you" description="Leave requests from the people you manage" icon={Inbox} />
      {!items?.length ? <Empty icon={Check} title="Nothing to approve" /> : (
        <ul className="divide-y">
          {items.map((l) => (
            <li key={l.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
              <Avatar name={l.name} />
              <div className="min-w-0 flex-1">
                <div className="font-medium">{l.name} <span className="font-normal text-muted">· {l.type_label}</span></div>
                <div className="text-sm">{range(l)} · {l.days} day{l.days === 1 ? "" : "s"}</div>
                <div className="text-xs text-muted">“{l.reason}” · asked {fmtDateTime(l.created_at)}</div>
              </div>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => setDeclining(l)}><X />Decline</Button>
                <Button size="sm" onClick={() => decide.mutate({ id: l.id, approve: true })} loading={decide.isPending && decide.variables?.id === l.id && decide.variables.approve}><Check />Approve</Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {declining && (
        <Dialog open onOpenChange={(o) => !o && setDeclining(null)}>
          <DialogContent title={`Decline ${declining.name}'s leave?`} description={`${declining.type_label}, ${range(declining)}`}>
            <div className="space-y-4">
              <Field label="Reason (they'll see this)"><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} autoFocus placeholder="Release that week; can you move it a week later?" /></Field>
              <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setDeclining(null)}>Back</Button>
                <Button variant="danger" disabled={note.trim().length < 2} loading={decide.isPending} onClick={() => decide.mutate({ id: declining.id, approve: false, note })}>Decline</Button></div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </Card>
  );
}

function TeamLeave() {
  const q = useQuery({ queryKey: ["leaves", "team"], queryFn: () => get<{ items: Leave[] }>(`/leaves?view=team&year=${new Date().getFullYear()}`) });
  const todayIso = new Date().toISOString().slice(0, 10);
  const items = (q.data?.items || []).filter((l) => l.end_date >= todayIso);
  if (q.isLoading) return <Spinner />;
  return (
    <Card>
      <CardHeader title="Upcoming leave in your team" description="Approved leave from today on. Pending requests show only to approvers." icon={Palmtree} />
      {!items.length ? <Empty icon={Palmtree} title="No one is away" /> : (
        <ul className="divide-y">
          {items.map((l) => (
            <li key={l.id} className="flex items-center gap-3 px-5 py-3">
              <Avatar name={l.name} />
              <div className="min-w-0 flex-1"><div className="font-medium">{l.name}</div><div className="text-sm text-muted">{l.type_label} · {range(l)}</div></div>
              {l.status === "pending" && <Badge tone="warning">Pending</Badge>}
              {l.start_date <= todayIso && <Badge tone="info">Away today</Badge>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
