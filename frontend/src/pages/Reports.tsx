import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BarChart3, Download, FileText, Users } from "lucide-react";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn, fmtDate } from "@/lib/utils";
import { Badge, Card, CardBody, CardHeader, Empty, PageHeader, Select, Spinner } from "@/components/ui";

interface Week { week: string; created: number; done: number; on_time: number; late: number; miss_rate: number | null; mean_lateness: number | null; hours: number; leave_days: number; load_avg: number | null; overloaded: number | null }
interface Report {
  scope: { who: string; people: number; from: string; to: string; weeks: number };
  totals: { created: number; done: number; finished_with_due: number; miss_rate: number | null; mean_lateness: number | null; hours: number; leave_days: number; load_cv_now: number | null };
  series: Week[]; by_source: Record<string, number>;
  people: { id: string; name: string; designation: string | null; done: number; late: number; miss_rate: number | null; hours: number; leave_days: number; load_now: number | null; open_now: number; overdue_now: number }[];
  sprints: { name: string; state: string; end: string | null; issues: number; done: number; points: number; points_done: number }[];
  load_tracking_since: string | null;
}

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const short = (iso: string) => new Date(iso + "T00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
const AX = { fontSize: 11, fill: "var(--color-muted)" };
const C = { primary: "var(--color-primary)", soft: "color-mix(in oklab, var(--color-primary) 35%, transparent)", warn: "var(--color-warning)", danger: "var(--color-danger)", ok: "var(--color-success)" };

function Chart({ title, desc, children }: { title: string; desc?: string; children: React.ReactElement }) {
  return (
    <Card>
      <CardHeader title={title} description={desc} />
      <CardBody><div className="h-56"><ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer></div></CardBody>
    </Card>
  );
}

export default function ReportsPage() {
  const { user } = useAuth();
  const [weeks, setWeeks] = useState(12);
  const [who, setWho] = useState("");
  const q = useQuery({ queryKey: ["report", weeks, who], queryFn: () => get<Report>(`/reports?weeks=${weeks}${who ? `&user_id=${who}` : ""}`) });
  const team = useQuery({ queryKey: ["report-people"], queryFn: () => get<Report>(`/reports?weeks=2`), enabled: !!user && user.role !== "employee" });
  const qs = `weeks=${weeks}${who ? `&user_id=${who}` : ""}`;
  const extras = useQuery({ queryKey: ["extras"], queryFn: () => get<{ notion: boolean; drive_enabled: boolean; drive_allowed: boolean }>("/integrations/available") });
  const share = useMutation({
    mutationFn: (to: "drive" | "notion") => post<{ url: string | null; name?: string }>(`/reports/${to}`, { weeks, user_id: who || null, format: "sheet" }),
    onSuccess: (r, to) => { toast.success(to === "drive" ? "Saved to your Google Drive as a Google Sheet." : "Sent to Notion."); if (r.url) window.open(r.url, "_blank", "noopener"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const r = q.data;
  const data = r?.series.map((w) => ({ ...w, label: short(w.week), miss: w.miss_rate == null ? null : Math.round(w.miss_rate * 100), load: w.load_avg == null ? null : Math.round(w.load_avg * 100) })) || [];
  return (
    <div>
      <PageHeader title="Reports" description={user?.role === "employee" ? "Your own trends: what you finished, on time or late, hours and leave." : "Trends for the people you look after. Download for a review or a manager."}
        action={<div className="flex flex-wrap gap-2">
          {team.data && team.data.people.length > 1 && <Select aria-label="Person" value={who} onChange={(e) => setWho(e.target.value)} className="h-9 w-48"><option value="">Everyone</option>{team.data.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>}
          <Select aria-label="Period" value={String(weeks)} onChange={(e) => setWeeks(+e.target.value)} className="h-9 w-36"><option value="4">4 weeks</option><option value="12">12 weeks</option><option value="26">6 months</option><option value="52">1 year</option></Select>
          <a href={`/api/reports/export.xlsx?${qs}`} className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-surface px-3 text-sm font-medium hover:bg-surface-2"><Download className="size-4" />Excel</a>
          <a href={`/api/reports/export.pdf?${qs}`} className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-surface px-3 text-sm font-medium hover:bg-surface-2"><FileText className="size-4" />PDF</a>
          {extras.data?.drive_enabled && <button onClick={() => share.mutate("drive")} disabled={share.isPending} title={extras.data.drive_allowed ? "" : "Reconnect Google on the Email page and allow Drive first"}
            className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-surface px-3 text-sm font-medium hover:bg-surface-2 disabled:opacity-60">Save to Drive</button>}
          {extras.data?.notion && <button onClick={() => share.mutate("notion")} disabled={share.isPending} className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-surface px-3 text-sm font-medium hover:bg-surface-2 disabled:opacity-60">Send to Notion</button>}
        </div>} />
      {q.isLoading || !r ? <Spinner /> : (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            {[["Finished", String(r.totals.done), `${r.totals.created} created`], ["Finished late", pct(r.totals.miss_rate), `of ${r.totals.finished_with_due} with a due date`],
              ["Average days late", r.totals.mean_lateness == null ? "—" : r.totals.mean_lateness.toFixed(1), "across finished tasks"],
              ["Hours logged", r.totals.hours.toLocaleString(), "from timesheets"], ["Leave days", r.totals.leave_days.toLocaleString(), "approved, working days"]].map(([l, v, h]) => (
              <Card key={l} className="p-4"><div className="text-xs text-muted">{l}</div><div className="mt-1 text-2xl font-semibold tabular-nums">{v}</div><div className="mt-1 text-xs text-muted">{h}</div></Card>
            ))}
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            <Chart title="Created and finished per week">
              <BarChart data={data}><CartesianGrid vertical={false} stroke="var(--color-border)" /><XAxis dataKey="label" tick={AX} tickLine={false} axisLine={false} /><YAxis allowDecimals={false} tick={AX} tickLine={false} axisLine={false} width={28} />
                <Tooltip /><Legend wrapperStyle={{ fontSize: 12 }} /><Bar dataKey="created" name="Created" fill={C.soft} radius={[3, 3, 0, 0]} /><Bar dataKey="done" name="Finished" fill={C.primary} radius={[3, 3, 0, 0]} /></BarChart>
            </Chart>
            <Chart title="Finished late" desc="Share of finished tasks done after their due date. Gaps: nothing with a due date finished that week.">
              <LineChart data={data}><CartesianGrid vertical={false} stroke="var(--color-border)" /><XAxis dataKey="label" tick={AX} tickLine={false} axisLine={false} /><YAxis unit="%" domain={[0, 100]} tick={AX} tickLine={false} axisLine={false} width={40} />
                <Tooltip formatter={(v) => `${v}%`} /><Line dataKey="miss" name="Finished late" stroke={C.danger} strokeWidth={2} dot={{ r: 3 }} connectNulls={false} /></LineChart>
            </Chart>
            <Chart title="Hours logged and leave per week">
              <BarChart data={data}><CartesianGrid vertical={false} stroke="var(--color-border)" /><XAxis dataKey="label" tick={AX} tickLine={false} axisLine={false} /><YAxis yAxisId="h" tick={AX} tickLine={false} axisLine={false} width={32} /><YAxis yAxisId="d" orientation="right" allowDecimals={false} tick={AX} tickLine={false} axisLine={false} width={28} />
                <Tooltip /><Legend wrapperStyle={{ fontSize: 12 }} /><Bar yAxisId="h" dataKey="hours" name="Hours" fill={C.primary} radius={[3, 3, 0, 0]} /><Bar yAxisId="d" dataKey="leave_days" name="Leave days" fill={C.warn} radius={[3, 3, 0, 0]} /></BarChart>
            </Chart>
            <Chart title="Average load" desc={r.load_tracking_since ? `Recorded daily since ${fmtDate(r.load_tracking_since)}. Over 100% means more promised than time allows.` : "Recorded daily from today on."}>
              <LineChart data={data}><CartesianGrid vertical={false} stroke="var(--color-border)" /><XAxis dataKey="label" tick={AX} tickLine={false} axisLine={false} /><YAxis unit="%" tick={AX} tickLine={false} axisLine={false} width={44} />
                <Tooltip formatter={(v) => `${v}%`} /><Line dataKey="load" name="Average load" stroke={C.primary} strokeWidth={2} dot={{ r: 3 }} connectNulls /></LineChart>
            </Chart>
          </div>
          {r.people.length > 1 && (
            <Card>
              <CardHeader title="People" icon={Users} description={`${short(r.scope.from)} – ${short(r.scope.to)}`} />
              <div className="overflow-x-auto"><table className="w-full text-sm">
                <thead className="text-left text-xs text-muted"><tr className="border-b"><th className="px-5 py-2 font-medium">Person</th><th className="px-3 text-right font-medium">Finished</th><th className="px-3 text-right font-medium">Late</th><th className="px-3 text-right font-medium">Share late</th><th className="px-3 text-right font-medium">Hours</th><th className="px-3 text-right font-medium">Leave days</th><th className="px-3 text-right font-medium">Load now</th><th className="px-3 text-right font-medium">Overdue now</th></tr></thead>
                <tbody className="divide-y">{r.people.map((p) => (
                  <tr key={p.id} className="hover:bg-surface-2"><td className="px-5 py-2.5"><button onClick={() => setWho(p.id)} className="font-medium hover:underline">{p.name}</button><div className="text-xs text-muted">{p.designation}</div></td>
                    <td className="px-3 text-right tabular-nums">{p.done}</td><td className="px-3 text-right tabular-nums">{p.late}</td><td className={cn("px-3 text-right tabular-nums", (p.miss_rate || 0) > 0.3 && "text-danger")}>{pct(p.miss_rate)}</td>
                    <td className="px-3 text-right tabular-nums">{p.hours}</td><td className="px-3 text-right tabular-nums">{p.leave_days}</td><td className={cn("px-3 text-right tabular-nums", (p.load_now || 0) > 1 && "font-semibold text-danger")}>{pct(p.load_now)}</td>
                    <td className="px-3 text-right tabular-nums">{p.overdue_now ? <Badge tone="danger">{p.overdue_now}</Badge> : 0}</td></tr>))}</tbody>
              </table></div>
            </Card>
          )}
          <div className="grid gap-6 xl:grid-cols-2">
            <Card>
              <CardHeader title="Where work came from" icon={BarChart3} />
              {Object.keys(r.by_source).length ? <CardBody className="space-y-2">{Object.entries(r.by_source).map(([k, v]) => {
                const max = Math.max(...Object.values(r.by_source));
                return <div key={k} className="flex items-center gap-3 text-sm"><span className="w-24 shrink-0 text-muted">{k}</span><div className="h-2 flex-1 rounded-full bg-surface-2"><div className="h-2 rounded-full bg-primary" style={{ width: `${(v / max) * 100}%` }} /></div><span className="w-8 text-right tabular-nums">{v}</span></div>;
              })}</CardBody> : <Empty icon={BarChart3} title="No new tasks in this period" />}
            </Card>
            <Card>
              <CardHeader title="Jira sprints" icon={BarChart3} />
              {r.sprints.length ? <ul className="divide-y">{r.sprints.map((s) => (
                <li key={s.name} className="flex items-center gap-3 px-5 py-2.5 text-sm"><span className="flex-1 font-medium">{s.name} {s.state === "active" && <Badge tone="info">Active</Badge>}</span>
                  <span className="tabular-nums text-muted">{s.done}/{s.issues} done</span><span className="w-28 text-right tabular-nums">{s.points_done}/{s.points} pts</span></li>))}</ul>
                : <Empty icon={BarChart3} title="No Jira sprints synced" />}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
