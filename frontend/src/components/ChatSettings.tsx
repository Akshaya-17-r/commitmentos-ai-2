import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessagesSquare, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { get, post, put } from "@/lib/api";
import { fmtDateTime } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader } from "@/components/ui";

interface ChatMe {
  slack: { available: boolean; found: boolean; on: boolean; commands: boolean };
  teams: { messages: boolean; reading: boolean; on: boolean; connected: boolean; account: string | null; last_sync: string | null; last_error: string | null; features: string[]; offered: string[] };
}

function Toggle({ on, label, onChange, disabled }: { on: boolean; label: string; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm">
      <input type="checkbox" role="switch" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="peer sr-only" />
      <span className="relative h-5 w-9 rounded-full bg-surface-2 ring-1 ring-border transition-colors peer-checked:bg-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary after:absolute after:left-0.5 after:top-0.5 after:size-4 after:rounded-full after:bg-white after:transition-transform peer-checked:after:translate-x-4" />
      {label}
    </label>
  );
}

export default function ChatSettings() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const q = useQuery({ queryKey: ["chat-me"], queryFn: () => get<ChatMe>("/chat/me") });
  const prefs = useMutation({ mutationFn: (b: Partial<Record<"slack" | "teams", boolean>>) => put<ChatMe>("/chat/me/prefs", b),
    onSuccess: (d) => qc.setQueryData(["chat-me"], d), onError: (e) => toast.error((e as Error).message) });
  const connect = useMutation({ mutationFn: () => post<{ url: string }>("/teams/connect"), onSuccess: (r) => { window.location.href = r.url; }, onError: (e) => toast.error((e as Error).message) });
  const sync = useMutation({ mutationFn: () => post<{ messages: number; tasks_created: number; error: string | null }>("/teams/sync"),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["chat-me"] }); r.error ? toast.error(r.error) : toast.success(`Read ${r.messages} new message${r.messages === 1 ? "" : "s"}; ${r.tasks_created} new task${r.tasks_created === 1 ? "" : "s"}.`); },
    onError: (e) => toast.error((e as Error).message) });
  const disconnect = useMutation({ mutationFn: () => post("/teams/disconnect"), onSuccess: () => { qc.invalidateQueries({ queryKey: ["chat-me"] }); toast.success("Teams disconnected."); } });

  useEffect(() => {
    const t = params.get("teams");
    if (!t) return;
    if (t === "connected") toast.success("Teams connected. Your recent chats are being read for tasks.");
    else toast.error(params.get("reason") || "Couldn't connect Teams.");
    setParams({}, { replace: true });
  }, [params, setParams]);

  const d = q.data;
  if (!d || (!d.slack.available && !d.teams.messages && !d.teams.reading)) return null;
  return (
    <Card className="lg:col-span-5">
      <CardHeader title="Slack and Microsoft Teams" icon={MessagesSquare} description="Get your CommitmentOS messages there, turn chat requests into tasks, and ask the assistant." />
      <CardBody className="grid gap-6 md:grid-cols-2">
        {d.slack.available && (
          <div className="space-y-2">
            <div className="flex items-center gap-2 font-medium">Slack {d.slack.found ? <Badge tone="success">Found you</Badge> : <Badge tone="warning">Not found</Badge>}</div>
            {d.slack.found ? (
              <>
                <Toggle on={d.slack.on} label="Send my notifications and read @mentions of me" onChange={(v) => prefs.mutate({ slack: v })} disabled={prefs.isPending} />
                <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
                  <li>Leave requests, handovers and the assistant's suggestions come with buttons.</li>
                  <li>When someone @mentions you in a channel HR chose, the AI adds any task it finds for you.</li>
                  {d.slack.commands && <li>Type <code className="rounded bg-surface-2 px-1">/commitment what's due this week?</code>, or message the bot.</li>}
                </ul>
              </>
            ) : <p className="text-sm text-muted">Your Slack account's email must be the same as your CommitmentOS email. Ask HR if they differ.</p>}
          </div>
        )}
        {(d.teams.messages || d.teams.reading) && (
          <div className="space-y-2">
            <div className="flex items-center gap-2 font-medium">Microsoft 365 {d.teams.connected && <Badge tone="success">Connected</Badge>}</div>
            <Toggle on={d.teams.on} label="Send my notifications to Teams and read what I allowed" onChange={(v) => prefs.mutate({ teams: v })} disabled={prefs.isPending} />
            {d.teams.reading && (d.teams.connected ? (
              <div className="space-y-2 text-sm">
                <p className="text-muted">Signed in as {d.teams.account}. Reading: {d.teams.features.map((f) => ({ chat: "Teams chats", mail: "Outlook mail", calendar: "Outlook calendar" } as Record<string, string>)[f]).join(", ") || "nothing"}. Last read {d.teams.last_sync ? fmtDateTime(d.teams.last_sync) : "not yet"}.</p>
                {d.teams.offered.some((f) => !d.teams.features.includes(f)) && <p className="text-xs text-warning">HR switched on more since you connected. Disconnect and connect again to allow it.</p>}
                {d.teams.last_error && <p className="text-danger">{d.teams.last_error}</p>}
                <div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => sync.mutate()} loading={sync.isPending}><RefreshCw />Read now</Button>
                  <Button size="sm" variant="ghost" onClick={() => disconnect.mutate()}>Disconnect</Button></div>
              </div>
            ) : (
              <div className="space-y-2 text-sm"><p className="text-muted">Sign in with Microsoft so the AI can read (never change) your {d.teams.offered.map((f) => ({ chat: "Teams chats", mail: "Outlook mail", calendar: "Outlook calendar" } as Record<string, string>)[f]).join(", ")}. Mail and chats become tasks; calendar busy time counts in planning and meetings.</p>
                <Button size="sm" onClick={() => connect.mutate()} loading={connect.isPending}>Connect Microsoft 365</Button></div>
            ))}
            {d.teams.messages && <p className="text-xs text-muted">Notifications reach you through your company's Teams Workflow.</p>}
          </div>
        )}
      </CardBody>
    </Card>
  );
}
