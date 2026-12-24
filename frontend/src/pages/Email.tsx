import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ExternalLink, Inbox, KeyRound, Loader2, Mail, RefreshCw, ShieldCheck, Sparkles, Unplug } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import type { EmailItem, GmailStatus } from "@/lib/types";
import { cn, dayLabel, fmtDateTime } from "@/lib/utils";
import { DraftReplyButton } from "@/components/Extras";
import { Badge, Button, Card, CardBody, CardHeader, Empty, ErrorText, PageHeader, Spinner } from "@/components/ui";

const CATEGORY: Record<string, string> = {
  task_request: "Request", meeting: "Meeting", deadline: "Deadline", update: "Update", approval: "Approval", leave_or_hr: "Leave / HR",
  fyi: "FYI", newsletter_or_promo: "Newsletter", personal: "Personal", other: "Other",
};

export default function EmailPage() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [view, setView] = useState<"work" | "all" | "waiting">("work");
  const status = useQuery({
    queryKey: ["gmail-status"], queryFn: () => get<GmailStatus>("/gmail/status"),
    refetchInterval: (q) => (q.state.data?.syncing ? 2000 : 30_000),
  });
  const s = status.data;
  const emails = useQuery({ queryKey: ["emails", view], queryFn: () => get<{ items: EmailItem[] }>(`/emails?view=${view}`), enabled: !!s?.connected });

  // A check finished: refresh the lists.
  const [wasSyncing, setWasSyncing] = useState(false);
  useEffect(() => {
    if (wasSyncing && s && !s.syncing) { qc.invalidateQueries({ queryKey: ["emails"] }); qc.invalidateQueries({ queryKey: ["tasks"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); }
    setWasSyncing(!!s?.syncing);
  }, [s?.syncing]); // eslint-disable-line react-hooks/exhaustive-deps

  // Coming back from Google.
  useEffect(() => {
    const ok = params.get("gmail"), err = params.get("gmail_error");
    if (ok === "connected") {
      const mail = params.get("mail") !== "0", cal = params.get("calendar") === "1";
      toast.success(mail && cal ? "Google connected. Reading your recent work email and your calendar now."
        : mail ? "Gmail connected. Calendar access wasn't given, so your Google Calendar won't show."
        : "Google Calendar connected. Gmail access wasn't given, so email won't be read.");
    }
    if (err) toast.error(err, { duration: 10_000 });
    if (ok || err) { setParams({}, { replace: true }); qc.invalidateQueries({ queryKey: ["gmail-status"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const connect = useMutation({
    mutationFn: () => post<{ url: string }>("/gmail/connect"),
    onSuccess: (r) => { window.location.href = r.url; },
    onError: (e) => toast.error((e as Error).message),
  });
  const sync = useMutation({
    mutationFn: () => post<{ started: boolean; message?: string }>("/gmail/sync"),
    onSuccess: (r) => { if (!r.started && r.message) toast(r.message); qc.invalidateQueries({ queryKey: ["gmail-status"] }); },
    onError: (e) => toast.error((e as Error).message),
  });
  const disconnect = useMutation({
    mutationFn: () => post("/gmail/disconnect"),
    onSuccess: () => { toast.success("Google disconnected. Your tasks were kept."); qc.invalidateQueries(); },
    onError: (e) => toast.error((e as Error).message),
  });

  if (status.isLoading) return <Spinner />;
  if (!s) return <Card className="p-5 text-sm text-danger">{(status.error as Error)?.message}</Card>;

  return (
    <div>
      <PageHeader title="Email" description="CommitmentOS reads your new work email and turns requests, meetings and deadlines into simple tasks." />
      {!s.gmail_configured || !s.ai_configured ? <SetupNeeded s={s} /> : null}

      {s.gmail_configured && !s.google_connected && (
        <Card className="mb-6">
          <CardBody className="flex flex-wrap items-center gap-5">
            <div className="rounded-xl bg-primary-soft p-3 text-primary"><Mail className="size-6" /></div>
            <div className="min-w-0 flex-1">
              <h2 className="font-semibold">Connect your Google account (Gmail and Calendar)</h2>
              <ul className="mt-1 space-y-0.5 text-sm text-muted">
                <li className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />Read-only: CommitmentOS can't send, delete or change your mail.</li>
                <li className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />Calendar: your events show on your CommitmentOS calendar. Tasks are added to Google only when you choose, and only events CommitmentOS made are ever changed.</li>
                <li className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />Only your inbox from the last 3 days, then new mail. Promotions and social mail are skipped.</li>
                <li className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />Your tasks are private. Your Team Lead and Manager only see how many you have.</li>
              </ul>
            </div>
            <Button size="lg" onClick={() => connect.mutate()} loading={connect.isPending}><Mail />Connect Google</Button>
          </CardBody>
        </Card>
      )}

      {s.google_connected && (
        <Card className="mb-6">
          <CardBody className="flex flex-wrap items-center gap-4">
            <div className="rounded-xl bg-success-soft p-3 text-success"><CheckCircle2 className="size-6" /></div>
            <div className="min-w-0 flex-1">
              <div className="font-semibold">{s.email}</div>
              <div className="text-sm text-muted">
                {s.syncing ? <span className="inline-flex items-center gap-1.5"><Loader2 className="size-3.5 animate-spin" />Checking your inbox and reading new email…</span>
                  : <>Last checked {fmtDateTime(s.last_sync_at)}{s.sync_minutes > 0 ? ` · checks every ${s.sync_minutes} min` : ""}</>}
              </div>
              <div className="mt-1 text-xs text-muted">{s.connected ? `${s.work_emails} work emails found in ${s.emails} read${s.waiting ? ` · ${s.waiting} waiting for AI` : ""}` : "Gmail access not given"}</div>
              <div className="mt-2 flex flex-wrap gap-2 text-xs">
                <Badge tone={s.connected ? "success" : "neutral"}>{s.connected ? "Gmail: reading" : "Gmail: no access"}</Badge>
                <Badge tone={s.calendar_connected ? "success" : "neutral"}>{s.calendar_connected ? `Calendar: read ${fmtDateTime(s.calendar_synced_at)}` : "Calendar: no access"}</Badge>
                {(!s.connected || !s.calendar_connected) && <button className="text-primary hover:underline" onClick={() => connect.mutate()}>Give the missing access</button>}
              </div>
            </div>
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => sync.mutate()} loading={sync.isPending} disabled={s.syncing}><RefreshCw className={cn(s.syncing && "animate-spin")} />Check now</Button>
              <Button variant="ghost" onClick={() => confirm("Disconnect Google? CommitmentOS stops reading your mail and calendar and forgets the emails and events it read. Events it already added to your Google Calendar stay there. Your tasks stay.") && disconnect.mutate()}><Unplug />Disconnect</Button>
            </div>
          </CardBody>
          {(s.last_error || s.calendar_error) && <div className="space-y-2 border-t px-5 py-3">{s.last_error && <ErrorText>{s.last_error}</ErrorText>}{s.calendar_error && <ErrorText>{s.calendar_error}</ErrorText>}</div>}
        </Card>
      )}

      {s.connected && (
        <Card>
          <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
            {(["work", "all", "waiting"] as const).map((v) => (
              <button key={v} onClick={() => setView(v)} className={cn("rounded-md px-3 py-1.5 text-sm", view === v ? "bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}>
                {v === "work" ? "Work email" : v === "all" ? "Everything read" : `Waiting for AI${s.waiting ? ` (${s.waiting})` : ""}`}
              </button>
            ))}
            <Link to="/tasks" className="ml-auto text-sm text-primary hover:underline">Open my tasks</Link>
          </div>
          {emails.isLoading ? <Spinner /> : !emails.data?.items.length ? (
            <Empty icon={Inbox} title={view === "work" ? "No work email found yet" : view === "waiting" ? "Nothing waiting" : "No email read yet"}
              text={view === "work" ? "New work email shows up here after each check." : undefined} />
          ) : <ul className="divide-y">{emails.data.items.map((e) => <EmailRow key={e.id} e={e} />)}</ul>}
        </Card>
      )}
    </div>
  );
}

function EmailRow({ e }: { e: EmailItem }) {
  const qc = useQueryClient();
  const retry = useMutation({ mutationFn: () => post(`/emails/${e.id}/retry`), onSuccess: () => qc.invalidateQueries({ queryKey: ["gmail-status"] }) });
  return (
    <li className="px-5 py-4">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{e.subject}</span>
            {e.category && <Badge tone={e.is_work ? "primary" : "neutral"}>{CATEGORY[e.category] || e.category}</Badge>}
            {e.status !== "analysed" && <Badge tone={e.status === "failed" ? "danger" : "warning"}>{e.status === "failed" ? "AI couldn't read it" : "Waiting for AI"}</Badge>}
          </div>
          <div className="text-xs text-muted">{e.from_name} · {fmtDateTime(e.received_at)}</div>
        </div>
        <DraftReplyButton emailId={e.id} subject={e.subject} />
        {e.open_url && <a href={e.open_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">{e.source === "outlook" ? "Open in Outlook" : "Open in Gmail"}<ExternalLink className="size-3" /></a>}
      </div>
      {e.summary && <p className="mt-2 flex gap-2 text-sm"><Sparkles className="mt-0.5 size-4 shrink-0 text-primary" />{e.summary}</p>}
      {e.ai_error && <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-danger"><AlertTriangle className="size-4" />{e.ai_error}
        <Button size="sm" variant="outline" onClick={() => retry.mutate()} loading={retry.isPending}>Try again</Button></div>}
      {e.tasks.length > 0 && (
        <ul className="mt-2 space-y-1 pl-6">
          {e.tasks.map((t) => <li key={t.id} className={cn("flex items-center gap-2 text-sm", t.status === "done" && "text-muted line-through")}>
            <CheckCircle2 className={cn("size-3.5", t.status === "done" ? "text-success" : "text-muted")} />{t.title}<span className="text-xs text-muted">· {dayLabel(t.due_date)}</span></li>)}
        </ul>
      )}
      {e.status === "analysed" && e.is_work && !e.tasks.length && <p className="mt-1 pl-6 text-xs text-muted">Nothing for you to do.</p>}
    </li>
  );
}

function SetupNeeded({ s }: { s: GmailStatus }) {
  return (
    <Card className="mb-6 border-warning/40">
      <CardHeader title="Gmail and AI aren't set up on this computer yet" icon={KeyRound}
        description="Whoever runs CommitmentOS adds these keys to backend/.env once, then restarts start.bat." />
      <CardBody className="space-y-3 text-sm">
        <div>Missing: {s.missing.map((m) => <code key={m} className="mr-1.5 rounded bg-surface-2 px-1.5 py-0.5 text-xs">{m}</code>)}</div>
        <ol className="list-decimal space-y-1 pl-5 text-muted">
          <li>In Google Cloud Console, create a project, enable the <b className="text-fg">Gmail API</b> and the <b className="text-fg">Google Calendar API</b>, and set up the OAuth consent screen (add each person's Gmail as a test user).</li>
          <li>Create an OAuth client of type <b className="text-fg">Web application</b> with this authorised redirect URI: <code className="rounded bg-surface-2 px-1.5 py-0.5 text-xs text-fg">{s.redirect_uri}</code></li>
          <li>Get a Gemini API key at aistudio.google.com.</li>
          <li>Put the values in <code className="text-fg">backend/.env</code> yourself (never in chat or GitHub) and restart.</li>
        </ol>
        <p className="text-muted">The full steps are in the README under "Connect Gmail and AI".</p>
      </CardBody>
    </Card>
  );
}
