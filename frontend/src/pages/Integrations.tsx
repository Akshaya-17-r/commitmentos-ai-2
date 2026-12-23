import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Cable, CheckCircle2, CircleAlert, Mail, RefreshCw, Workflow } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { fmtDateTime } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader, PageHeader, Spinner } from "@/components/ui";

interface St {
  ai: { provider: string; gemini_key: boolean; gemini_model: string; ollama_url: string; ollama_model: string; fallback: boolean; ollama_running?: boolean; ollama_models?: string[]; ollama_has_model?: boolean };
  google: { configured: boolean; connected_people: number };
  jira: { configured: boolean; last_sync_at: string | null; last_error: string | null };
  n8n: { webhook: boolean; signed: boolean; intake: boolean; deliveries: { event: string; at: string; status: number | null; error: string | null }[] };
  slack?: { configured: boolean; socket: boolean; connected: boolean | null; digest_channel: string | null; read_channels: string[]; last_error: string | null; matched_people: number };
  more?: { zoom: boolean; notion: boolean; drive: boolean; outlook: boolean; ms_features: string };
  teams?: { webhook: boolean; graph: boolean; connected_people: number; last_error: string | null; last_post_at: string | null };
}

const Ok = ({ ok, children }: { ok: boolean; children: React.ReactNode }) => (
  <div className="flex items-center gap-2 text-sm">{ok ? <CheckCircle2 className="size-4 text-success" /> : <CircleAlert className="size-4 text-warning" />}<span>{children}</span></div>
);

export default function IntegrationsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["integrations"], queryFn: () => get<St>("/integrations/status"), refetchInterval: 15_000 });
  const ping = useMutation({ mutationFn: () => post("/integrations/n8n/test"), onSuccess: () => { toast.success("Test event sent. Check n8n."); setTimeout(() => qc.invalidateQueries({ queryKey: ["integrations"] }), 1500); }, onError: (e) => toast.error((e as Error).message) });
  if (q.isLoading || !q.data) return <Spinner />;
  const { ai, google, jira, n8n, slack, teams } = q.data;
  return (
    <div>
      <PageHeader title="Integrations" description="What CommitmentOS is connected to. Keys live only in backend/.env on this computer; change them there and restart." action={<Button variant="outline" onClick={() => q.refetch()}><RefreshCw />Check again</Button>} />
      <CheckAll />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="AI" icon={Bot} description={ai.provider === "ollama" ? "Local model through Ollama: email text never leaves this computer." : "Google Gemini."} />
          <CardBody className="space-y-2">
            <Ok ok>Using <b>{ai.provider === "ollama" ? `Ollama · ${ai.ollama_model}` : `Gemini · ${ai.gemini_model}`}</b> (AI_PROVIDER)</Ok>
            {ai.provider === "ollama" && (<>
              <Ok ok={!!ai.ollama_running}>{ai.ollama_running ? `Ollama is running at ${ai.ollama_url}` : `Ollama isn't running at ${ai.ollama_url}. Open the Ollama app or run: ollama serve`}</Ok>
              {ai.ollama_running && <Ok ok={!!ai.ollama_has_model}>{ai.ollama_has_model ? `${ai.ollama_model} is installed` : `Run: ollama pull ${ai.ollama_model}`}</Ok>}
              <Ok ok={ai.gemini_key || !ai.fallback}>{ai.fallback ? (ai.gemini_key ? "Falls back to Gemini when Ollama is off" : "No Gemini key, so no fallback when Ollama is off") : "No fallback (AI_FALLBACK_TO_GEMINI=false)"}</Ok>
            </>)}
            {ai.provider !== "ollama" && <Ok ok={ai.gemini_key}>{ai.gemini_key ? "Gemini key is set" : "Add GEMINI_API_KEY, or set AI_PROVIDER=ollama"}</Ok>}
            <p className="pt-1 text-xs text-muted">Email and chat messages go through a LangGraph pipeline: quick checks skip newsletters and automated mail before any AI call, then the AI's tasks are checked and de-duplicated.</p>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Google (Gmail + Calendar)" icon={Mail} />
          <CardBody className="space-y-2">
            <Ok ok={google.configured}>{google.configured ? "Google sign-in is set up" : "Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET"}</Ok>
            <Ok ok={google.connected_people > 0}>{google.connected_people} {google.connected_people === 1 ? "person has" : "people have"} connected Google</Ok>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Jira" icon={Cable} />
          <CardBody className="space-y-2">
            <Ok ok={jira.configured}>{jira.configured ? "Jira token is set" : "Add JIRA_BASE_URL, JIRA_EMAIL and JIRA_API_TOKEN"}</Ok>
            {jira.configured && <Ok ok={!jira.last_error}>{jira.last_error || `Last read ${fmtDateTime(jira.last_sync_at)}`}</Ok>}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="n8n" icon={Workflow} description="Every notification is also sent to n8n as a signed event, and n8n can add tasks." action={n8n.webhook ? <Button size="sm" variant="outline" onClick={() => ping.mutate()} loading={ping.isPending}>Send test event</Button> : undefined} />
          <CardBody className="space-y-2">
            <Ok ok={n8n.webhook}>{n8n.webhook ? "Events go to N8N_WEBHOOK_URL" : "Set N8N_WEBHOOK_URL (e.g. http://localhost:5678/webhook/commitmentos)"}</Ok>
            <Ok ok={n8n.signed}>{n8n.signed ? "Events are signed (N8N_SECRET)" : "Set N8N_SECRET so n8n can check events are real"}</Ok>
            <Ok ok={n8n.intake}>{n8n.intake ? "n8n can create tasks at /api/integrations/tasks" : "Set N8N_INTAKE_KEY to let n8n create tasks"}</Ok>
            {n8n.deliveries.length > 0 && (
              <ul className="mt-2 divide-y rounded-lg border text-xs">
                {n8n.deliveries.slice(0, 6).map((d, i) => (
                  <li key={i} className="flex items-center gap-2 px-3 py-1.5"><span className="flex-1 truncate font-mono">{d.event}</span><span className="text-muted">{fmtDateTime(d.at)}</span>
                    <Badge tone={d.status && d.status < 300 ? "success" : "danger"}>{d.status && d.status < 300 ? "delivered" : d.error || `HTTP ${d.status}`}</Badge></li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
        {slack && (
          <Card>
            <CardHeader title="Slack" icon={Cable} />
            <CardBody className="space-y-2">
              <Ok ok={slack.configured}>{slack.configured ? "Slack bot token is set" : "Add SLACK_BOT_TOKEN (and SLACK_APP_TOKEN for commands)"}</Ok>
              {slack.configured && <>
                <Ok ok={slack.socket && slack.connected !== false}>{slack.socket ? (slack.connected ? "/commitment and buttons are live (Socket Mode)" : "Socket Mode is starting…") : "Add SLACK_APP_TOKEN to use /commitment and buttons"}</Ok>
                <Ok ok={slack.matched_people > 0}>{slack.matched_people} people found in Slack by email</Ok>
                <Ok ok={!!slack.digest_channel}>{slack.digest_channel ? `Daily digest goes to ${slack.digest_channel}` : "Set SLACK_DIGEST_CHANNEL for a daily digest"}</Ok>
                <Ok ok={slack.read_channels.length > 0}>{slack.read_channels.length ? `AI reads ${slack.read_channels.join(", ")} for tasks` : "Set SLACK_READ_CHANNELS to turn messages into tasks"}</Ok>
                {slack.last_error && <Ok ok={false}>{slack.last_error}</Ok>}
              </>}
            </CardBody>
          </Card>
        )}
        {(slack?.configured || teams?.webhook) && <ChatTest />}
        {q.data?.more && (
          <Card>
            <CardHeader title="More integrations" icon={Cable} />
            <CardBody className="space-y-2">
              <Ok ok={q.data.more.outlook}>{q.data.more.outlook ? `Microsoft sign-in reads: ${q.data.more.ms_features.replace(/,/g, ", ")}` : "Outlook mail and calendar: add the Microsoft app (MS_CLIENT_ID/SECRET) and MS_FEATURES"}</Ok>
              <Ok ok={q.data.more.zoom}>{q.data.more.zoom ? "Zoom links can be added to meetings" : "Zoom: add ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET"}</Ok>
              <Ok ok={q.data.more.drive}>{q.data.more.drive ? "People can save reports to their Google Drive (they allow Drive when connecting Google)" : "Google Drive: needs Google sign-in set up"}</Ok>
              <Ok ok={q.data.more.notion}>{q.data.more.notion ? "Reports and project status can be sent to Notion" : "Notion: add NOTION_TOKEN and NOTION_PARENT_PAGE_ID"}</Ok>
            </CardBody>
          </Card>
        )}
        {teams && (
          <Card>
            <CardHeader title="Microsoft Teams" icon={Cable} />
            <CardBody className="space-y-2">
              <Ok ok={teams.webhook}>{teams.webhook ? "Messages and digests go through your Teams Workflow" : "Add TEAMS_WORKFLOW_URL for DMs and digests"}</Ok>
              <Ok ok={teams.graph}>{teams.graph ? `${teams.connected_people} people connected Microsoft for chat reading` : "Add MS_CLIENT_ID and MS_CLIENT_SECRET to read Teams chats"}</Ok>
              {teams.last_post_at && <Ok ok>Last message posted {fmtDateTime(teams.last_post_at)}</Ok>}
              {teams.last_error && <Ok ok={false}>{teams.last_error}</Ok>}
            </CardBody>
          </Card>
        )}
      </div>
    </div>
  );
}


function ChatTest() {
  const send = useMutation({ mutationFn: (what: "test" | "digest") => post<Record<string, string>>(`/chat/${what}`),
    onSuccess: (r) => Object.entries(r).forEach(([k, v]) => (v.startsWith("failed") || v.startsWith("not") ? toast.error : toast.success)(`${k === "slack" ? "Slack" : "Teams"}: ${v}`)),
    onError: (e) => toast.error((e as Error).message) });
  return (
    <Card>
      <CardHeader title="Try Slack and Teams" icon={Cable} description="Checks the real connection. Nothing is reported as working unless the service accepted it." />
      <CardBody className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => send.mutate("test")} loading={send.isPending && send.variables === "test"}>Send me a test message</Button>
        <Button variant="outline" onClick={() => send.mutate("digest")} loading={send.isPending && send.variables === "digest"}>Post today's digest now</Button>
      </CardBody>
    </Card>
  );
}


interface Check { name: string; state: "ok" | "warn" | "fail" | "skip"; detail: string; fix: string | null; ms: number | null }

function CheckAll() {
  const run = useMutation({ mutationFn: () => post<{ at: string; summary: Record<string, number>; checks: Check[] }>("/integrations/check"), onError: (e) => toast.error((e as Error).message) });
  const tone = { ok: "success", warn: "warning", fail: "danger", skip: "neutral" } as const;
  const label = { ok: "Works", warn: "Look at this", fail: "Not working", skip: "Not set up" };
  const r = run.data;
  return (
    <Card className="mb-6">
      <CardHeader title="Check all connections" icon={CheckCircle2}
        description="Makes one small real call to each service and says exactly what answered. Teams and Slack messages aren't sent here; use the test buttons below for that."
        action={<Button onClick={() => run.mutate()} loading={run.isPending}><RefreshCw />{r ? "Check again" : "Check now"}</Button>} />
      {r && (
        <>
          <div className="flex flex-wrap gap-2 px-5 pt-3 text-sm">
            <Badge tone="success">{r.summary.ok} working</Badge>{r.summary.warn > 0 && <Badge tone="warning">{r.summary.warn} to look at</Badge>}
            {r.summary.fail > 0 && <Badge tone="danger">{r.summary.fail} not working</Badge>}{r.summary.skip > 0 && <Badge tone="neutral">{r.summary.skip} not set up</Badge>}
            <span className="text-xs text-muted">Checked {fmtDateTime(r.at)} · also saved to backend\connection-report.json</span>
          </div>
          <ul className="divide-y">{r.checks.map((c, i) => (
            <li key={i} className="flex items-start gap-3 px-5 py-3 text-sm">
              <Badge tone={tone[c.state]}>{label[c.state]}</Badge>
              <div className="min-w-0 flex-1"><div className="font-medium">{c.name}{c.ms != null && <span className="ml-2 text-xs font-normal text-muted">{c.ms < 1000 ? `${c.ms} ms` : `${(c.ms / 1000).toFixed(1)} s`}</span>}</div>
                <div className="text-muted">{c.detail}</div>{c.fix && c.state !== "ok" && <div className="mt-0.5 text-xs">Fix: {c.fix}</div>}</div>
            </li>))}</ul>
        </>
      )}
    </Card>
  );
}
