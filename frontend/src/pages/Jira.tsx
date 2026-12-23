import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, KeyRound, RefreshCw, Users } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Sprint, User } from "@/lib/types";
import { dayLabel, fmtDateTime } from "@/lib/utils";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Empty, ErrorText, PageHeader, Select, Spinner } from "@/components/ui";

interface Status { configured: boolean; site: string | null; last_sync_at: string | null; my_issues: number; last_error?: string | null; last_result?: Record<string, number> | null; jql?: string; sync_minutes?: number; missing?: string[] }
interface JPerson { account_id: string; display_name: string | null; email: string | null; user_id: string | null; user_name: string | null; manual: boolean; open_issues: number }

export default function JiraPage() {
  const { user } = useAuth();
  const isHr = user?.role === "hr";
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["jira-status"], queryFn: () => get<Status>("/jira/status") });
  const sprints = useQuery({ queryKey: ["jira-sprints"], queryFn: () => get<{ items: Sprint[]; site: string | null }>("/jira/sprints") });
  const sync = useMutation({
    mutationFn: () => post<Record<string, number>>("/jira/sync"),
    onSuccess: (r) => { ["jira-status", "jira-sprints", "jira-people", "tasks", "dashboard"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); toast.success(`Read ${r.issues} issues: ${r.tasks_created} new tasks, ${r.tasks_updated} updated.`); },
    onError: (e) => toast.error((e as Error).message),
  });
  const s = st.data;
  return (
    <div>
      <PageHeader title="Jira" description="Jira issues show up as read-only tasks for whoever they're assigned to. Sprint progress for your people is below."
        action={isHr && s?.configured ? <Button variant="outline" onClick={() => sync.mutate()} loading={sync.isPending}><RefreshCw />Sync now</Button> : undefined} />
      {st.isLoading ? <Spinner /> : s && !s.configured ? (
        <Card className="mb-6 border-warning/40">
          <CardHeader title="Jira isn't connected yet" icon={KeyRound} description={isHr ? "Whoever runs CommitmentOS adds these to backend/.env and restarts it." : "Ask HR to connect it."} />
          {isHr && <CardBody className="space-y-2 text-sm text-muted">
            <div>Missing: {s.missing?.map((m) => <code key={m} className="mr-1.5 rounded bg-surface-2 px-1.5 py-0.5 text-xs text-fg">{m}</code>)}</div>
            <p>Make an API token at id.atlassian.com → Security → API tokens, using an account that can see the projects. Put the site address, that account's email and the token in backend/.env yourself. The README has the steps.</p>
          </CardBody>}
        </Card>
      ) : s && (
        <Card className="mb-6 flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
          <span>Connected to <a href={s.site || "#"} target="_blank" rel="noreferrer" className="font-medium text-primary hover:underline">{s.site?.replace("https://", "")}</a></span>
          <span className="text-muted">· last read {fmtDateTime(s.last_sync_at)}{s.sync_minutes ? `, every ${s.sync_minutes} min` : ""}</span>
          {isHr && s.last_result && <span className="text-muted">· {s.last_result.issues} issues, {s.last_result.unmatched_people} people not matched</span>}
          {isHr && s.last_error && <div className="w-full"><ErrorText>{s.last_error}</ErrorText></div>}
        </Card>
      )}

      <div className="space-y-6">
        {sprints.isLoading ? <Spinner /> : !sprints.data?.items.length ? (
          <Card><Empty icon={Users} title="No active sprint for your people" text={s?.configured ? "Issues in an active sprint, assigned to people you lead, show here." : undefined} /></Card>
        ) : sprints.data.items.map((sp) => <SprintCard key={sp.name} sp={sp} />)}
        {isHr && s?.configured && <PeopleMatch />}
      </div>
    </div>
  );
}

function Bar({ done, prog, todo }: { done: number; prog: number; todo: number }) {
  const n = done + prog + todo || 1;
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-surface-2" role="img" aria-label={`${done} done, ${prog} in progress, ${todo} to do`}>
      <div className="bg-success" style={{ width: `${(done / n) * 100}%` }} /><div className="bg-info" style={{ width: `${(prog / n) * 100}%` }} /><div className="bg-muted/30" style={{ width: `${(todo / n) * 100}%` }} />
    </div>
  );
}

export function SprintCard({ sp, compact }: { sp: Sprint; compact?: boolean }) {
  const t = sp.total;
  return (
    <Card>
      <CardHeader title={sp.name} description={`${sp.end ? `Ends ${dayLabel(sp.end)} · ` : ""}${t.done} done, ${t.in_progress} in progress, ${t.todo} to do${t.points ? ` · ${t.points_done}/${t.points} points` : ""}`} />
      <div className="px-5 pt-3"><Bar done={t.done} prog={t.in_progress} todo={t.todo} /></div>
      <ul className="divide-y">
        {sp.people.slice(0, compact ? 5 : 100).map((p) => (
          <li key={p.name} className="flex items-center gap-3 px-5 py-2.5 text-sm">
            <Avatar name={p.name} className="size-7" />
            <div className="w-36 truncate">{p.name}</div>
            <div className="flex-1"><Bar done={p.done} prog={p.in_progress} todo={p.todo} /></div>
            <div className="w-40 text-right text-xs tabular-nums text-muted">{p.done}/{p.done + p.in_progress + p.todo} done{p.points ? ` · ${p.points} pts` : ""}</div>
            {p.overdue > 0 && <Badge tone="danger"><AlertTriangle className="size-3" />{p.overdue} overdue</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function PeopleMatch() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["jira-people"], queryFn: () => get<{ items: JPerson[] }>("/jira/people") });
  const emps = useQuery({ queryKey: ["users", "active=true"], queryFn: () => get<{ items: User[] }>("/users?active=true") });
  const set = useMutation({
    mutationFn: ({ acc, uid }: { acc: string; uid: string | null }) => post(`/jira/people/${acc}`, { user_id: uid }),
    onSuccess: () => { ["jira-people", "jira-sprints", "jira-status"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); toast.success("Saved. Their issues are synced now."); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card>
      <CardHeader title="Jira people" description="Matched by email, or by exact name when Jira hides emails. Fix any match here." icon={Users} />
      {q.isLoading ? <Spinner /> : !q.data?.items.length ? <Empty icon={Users} title="No assignees found yet" /> : (
        <ul className="divide-y">
          {q.data.items.map((p) => (
            <li key={p.account_id} className="flex flex-wrap items-center gap-3 px-5 py-2.5 text-sm">
              <div className="min-w-0 flex-1"><div className="font-medium">{p.display_name}</div><div className="text-xs text-muted">{p.email || "email hidden by Jira"} · {p.open_issues} open issues</div></div>
              {!p.user_id && <Badge tone="warning">Not matched</Badge>}
              {p.manual && <Badge>Set by hand</Badge>}
              <Select aria-label={`Employee for ${p.display_name}`} className="w-56" value={p.user_id || ""} onChange={(e) => set.mutate({ acc: p.account_id, uid: e.target.value || null })}>
                <option value="">Not one of our employees</option>
                {(emps.data?.items || []).map((u) => <option key={u.id} value={u.id}>{u.name} ({u.employee_id})</option>)}
              </Select>
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-center gap-1 border-t px-5 py-2 text-xs text-muted"><ExternalLink className="size-3" />CommitmentOS only reads from Jira. It never changes issues.</div>
    </Card>
  );
}
