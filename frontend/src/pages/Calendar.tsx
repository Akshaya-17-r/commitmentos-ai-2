import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, ExternalLink, MapPin, Palmtree, PartyPopper, RefreshCw, ShieldCheck, Users, Video } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import type { CalEvent, CalLeave, CalendarData, Holiday, Task } from "@/lib/types";
import { cn, dayLabel, fmtDateTime, isoDay, timeLabel } from "@/lib/utils";
import { Badge, Button, Card, CardHeader, Empty, PageHeader, Spinner } from "@/components/ui";
import { TaskDialog, TaskRow } from "@/components/tasks";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
type Layer = "tasks" | "meetings" | "events" | "leave" | "team" | "holidays";
const LAYERS: { key: Layer; label: string; dot: string }[] = [
  { key: "tasks", label: "My tasks", dot: "bg-primary" },
  { key: "meetings", label: "Meetings", dot: "bg-[oklch(0.55_0.15_200)]" },
  { key: "events", label: "Google Calendar", dot: "bg-info" },
  { key: "leave", label: "My leave", dot: "bg-success" },
  { key: "team", label: "Team leave", dot: "bg-warning" },
  { key: "holidays", label: "Holidays", dot: "bg-[oklch(0.55_0.18_330)]" },
];

function monthStart(iso: string) { const d = new Date(iso + "T00:00:00"); return new Date(d.getFullYear(), d.getMonth(), 1); }
const spans = (s: string, e: string, day: string) => s <= day && day <= e;

export default function CalendarPage() {
  const qc = useQueryClient();
  const [month, setMonth] = useState(() => monthStart(isoDay(new Date())));
  const cells = useMemo(() => {
    const offset = (month.getDay() + 6) % 7;
    const start = new Date(month); start.setDate(1 - offset);
    return Array.from({ length: 42 }, (_, i) => { const d = new Date(start); d.setDate(start.getDate() + i); return d; });
  }, [month]);
  const range = { start: isoDay(cells[0]), end: isoDay(cells[41]) };
  const q = useQuery({ queryKey: ["calendar", range.start], queryFn: () => get<CalendarData>(`/calendar?start=${range.start}&end=${range.end}`), refetchInterval: 60_000 });
  const [layers, setLayers] = useState<Record<Layer, boolean>>(() => {
    try { return { tasks: true, meetings: true, events: true, leave: true, team: true, holidays: true, ...JSON.parse(localStorage.getItem("cos.layers") || "{}") }; }
    catch { return { tasks: true, meetings: true, events: true, leave: true, team: true, holidays: true }; }
  });
  const toggleLayer = (k: Layer) => { const n = { ...layers, [k]: !layers[k] }; setLayers(n); try { localStorage.setItem("cos.layers", JSON.stringify(n)); } catch { /* ignore */ } };
  const today = q.data?.today || isoDay(new Date());
  const [selected, setSelected] = useState(today);
  const [editing, setEditing] = useState<Task | "new" | null>(null);

  const sync = useMutation({
    mutationFn: () => post<{ events: number }>("/calendar/sync"),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["calendar"] }); toast.success(`Google Calendar read: ${r.events} events.`); },
    onError: (e) => toast.error((e as Error).message),
  });
  const setting = useMutation({
    mutationFn: (b: { push_tasks?: boolean; push_leave?: boolean }) => post("/calendar/settings", b),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["calendar"] }); qc.invalidateQueries({ queryKey: ["gmail-status"] }); },
    onError: (e) => toast.error((e as Error).message),
  });

  const d = q.data;
  const dayItems = (day: string) => ({
    holidays: layers.holidays ? (d?.holidays || []).filter((h) => h.date === day) : [],
    leaves: (d?.leaves || []).filter((l) => spans(l.start_date, l.end_date, day) && (l.mine ? layers.leave : layers.team)),
    events: layers.events ? (d?.events || []).filter((e) => spans(e.start_date, e.end_date, day)) : [],
    tasks: layers.tasks ? (d?.tasks || []).filter((t) => t.due_date === day) : [],
    meetings: layers.meetings ? (d?.meetings || []).filter((m) => m.date === day).sort((a, b) => a.start.localeCompare(b.start)) : [],
  });
  const sel = dayItems(selected);

  return (
    <div>
      <PageHeader title="Calendar" description="Your tasks, your Google Calendar, leave and holidays in one place." />
      <Card className="mb-4 flex flex-wrap items-center gap-3 px-4 py-3">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Show on calendar">
          {LAYERS.map((l) => (
            <button key={l.key} onClick={() => toggleLayer(l.key)} aria-pressed={layers[l.key]}
              className={cn("inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs transition-colors", layers[l.key] ? "bg-surface-2 font-medium" : "text-muted opacity-60")}>
              <span className={cn("size-2 rounded-full", l.dot)} />{l.label}
            </button>
          ))}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2 text-xs text-muted">
          {d?.google.connected ? (<>
            <span>Google read {fmtDateTime(d.google.synced_at)}</span>
            <Button size="sm" variant="outline" onClick={() => sync.mutate()} loading={sync.isPending}><RefreshCw />Refresh</Button>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={d.google.push_tasks} onChange={(e) => setting.mutate({ push_tasks: e.target.checked })} className="accent-[var(--color-primary)]" />Add new dated tasks to Google</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={d.google.push_leave} onChange={(e) => setting.mutate({ push_leave: e.target.checked })} className="accent-[var(--color-primary)]" />Add my approved leave</label>
          </>) : (
            <Link to="/email"><Button size="sm" variant="soft">{d?.google.google_account ? "Give calendar access" : "Connect Google Calendar"}</Button></Link>
          )}
        </div>
        {d?.google.error && <p className="w-full text-xs text-danger">{d.google.error}</p>}
      </Card>

      <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <h2 className="font-semibold">{month.toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</h2>
            <div className="flex items-center gap-1">
              <Button variant="outline" size="sm" onClick={() => { setMonth(monthStart(today)); setSelected(today); }}>Today</Button>
              <Button variant="ghost" size="icon" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))} aria-label="Previous month"><ChevronLeft /></Button>
              <Button variant="ghost" size="icon" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))} aria-label="Next month"><ChevronRight /></Button>
            </div>
          </div>
          <div className="grid grid-cols-7 border-b bg-surface-2 text-center text-xs font-medium text-muted">{WEEKDAYS.map((w) => <div key={w} className="py-2">{w}</div>)}</div>
          {q.isLoading ? <Spinner /> : (
            <div className="grid grid-cols-7">
              {cells.map((c) => {
                const iso = isoDay(c);
                const it = dayItems(iso);
                const inMonth = c.getMonth() === month.getMonth();
                const weekend = c.getDay() === 0 || c.getDay() === 6;
                const chips: { key: string; text: string; cls: string }[] = [
                  ...it.holidays.map((h) => ({ key: "h" + h.id, text: h.name, cls: "bg-[oklch(0.95_0.04_330)] text-[oklch(0.45_0.16_330)] dark:bg-[oklch(0.3_0.06_330)] dark:text-[oklch(0.85_0.08_330)]" })),
                  ...it.leaves.map((l) => ({ key: "l" + l.id, text: l.mine ? `${l.type_label}${l.status === "pending" ? " (pending)" : ""}` : `${l.name.split(" ")[0]} away`, cls: l.mine ? "bg-success-soft text-success" : "bg-warning-soft text-[oklch(0.5_0.12_65)] dark:text-warning" })),
                  ...it.meetings.map((m) => ({ key: "m" + m.id, text: `${timeLabel(m.start)} ${m.title}`, cls: "bg-[oklch(0.95_0.04_200)] text-[oklch(0.42_0.12_200)] dark:bg-[oklch(0.3_0.05_200)] dark:text-[oklch(0.85_0.08_200)]" })),
                  ...it.events.map((e) => ({ key: "e" + e.id, text: `${e.start_time ? timeLabel(e.start_time) + " " : ""}${e.title}`, cls: "bg-info-soft text-info" })),
                  ...it.tasks.map((t) => ({ key: "t" + t.id, text: `${t.due_time ? timeLabel(t.due_time) + " " : ""}${t.title}`, cls: t.status === "done" ? "text-muted line-through" : t.overdue ? "bg-danger-soft text-danger" : "bg-primary-soft text-primary" })),
                ];
                return (
                  <button key={iso} onClick={() => setSelected(iso)} aria-pressed={selected === iso} aria-label={`${dayLabel(iso, today)}: ${chips.length} items`}
                    className={cn("min-h-28 border-b border-r p-1.5 text-left transition-colors hover:bg-surface-2 [&:nth-child(7n)]:border-r-0",
                      (!inMonth || weekend) && "bg-surface-2/50", !inMonth && "text-muted", selected === iso && "bg-primary-soft/60 ring-2 ring-inset ring-primary")}>
                    <div className={cn("mb-1 flex size-6 items-center justify-center rounded-full text-xs", iso === today && "bg-primary font-semibold text-primary-fg")}>{c.getDate()}</div>
                    <div className="space-y-0.5">
                      {chips.slice(0, 3).map((ch) => <div key={ch.key} className={cn("truncate rounded px-1 py-0.5 text-[11px] leading-tight", ch.cls)}>{ch.text}</div>)}
                      {chips.length > 3 && <div className="px-1 text-[11px] text-muted">+{chips.length - 3} more</div>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title={dayLabel(selected, today)} description={new Date(selected + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}
            action={<Button size="sm" variant="outline" onClick={() => setEditing("new")}>Add task</Button>} />
          <DayPanel day={sel} today={today} googleOn={!!d?.google.connected} onEdit={setEditing} />
        </Card>
      </div>
      {editing && <TaskDialog task={editing === "new" ? null : editing} defaultDate={editing === "new" ? selected : undefined}
        onClose={() => { setEditing(null); qc.invalidateQueries({ queryKey: ["calendar"] }); }} />}
    </div>
  );
}

function DayPanel({ day, today, googleOn, onEdit }: { day: { holidays: Holiday[]; leaves: CalLeave[]; events: CalEvent[]; tasks: Task[]; meetings: CalendarData["meetings"] }; today: string; googleOn: boolean; onEdit: (t: Task) => void }) {
  const empty = !day.holidays.length && !day.leaves.length && !day.events.length && !day.tasks.length && !day.meetings.length;
  if (empty) return <Empty icon={CalendarDays} title="Nothing on this day" />;
  return (
    <div className="divide-y">
      {day.holidays.map((h) => (
        <div key={h.id} className="flex items-center gap-3 px-5 py-3 text-sm"><PartyPopper className="size-4 text-[oklch(0.55_0.18_330)]" /><span className="font-medium">{h.name}</span>{h.optional && <Badge>Optional holiday</Badge>}</div>
      ))}
      {day.leaves.map((l) => (
        <div key={l.id} className="flex items-center gap-3 px-5 py-3 text-sm">
          <Palmtree className={cn("size-4", l.mine ? "text-success" : "text-warning")} />
          <span><span className="font-medium">{l.mine ? "You" : l.name}</span> · {l.type_label}{l.half_day ? " (half day)" : ""}</span>
          {l.status === "pending" && <Badge tone="warning">Pending</Badge>}
        </div>
      ))}
      {day.meetings.map((m) => (
        <div key={m.id} className="flex items-start gap-3 px-5 py-3 text-sm">
          <Users className="mt-0.5 size-4 text-[oklch(0.55_0.15_200)]" />
          <div className="min-w-0 flex-1">
            <div className="font-medium">{m.title}</div>
            <div className="text-xs text-muted">{timeLabel(m.start)} – {timeLabel(m.end)} · {m.mine ? "You organised" : `From ${m.organizer_name}`}{!m.mine && m.response ? ` · you said ${m.response}` : ""}</div>
            <div className="mt-1 flex gap-3 text-xs">{m.meet && <a href={m.meet} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline"><Video className="size-3" />Join Meet</a>}<Link to="/meetings" className="text-primary hover:underline">Details</Link></div>
          </div>
        </div>
      ))}
      {day.events.map((e) => (
        <div key={e.id} className="px-5 py-3 text-sm">
          <div className="flex items-start gap-3">
            <span className="mt-1.5 size-2 shrink-0 rounded-full bg-info" />
            <div className="min-w-0 flex-1">
              <div className="font-medium">{e.title}</div>
              <div className="text-xs text-muted">{e.all_day ? "All day" : `${timeLabel(e.start_time)} – ${timeLabel(e.end_time)}`}{!e.busy && " · shown as free"}</div>
              {e.location && <div className="mt-0.5 flex items-center gap-1 text-xs text-muted"><MapPin className="size-3" />{e.location}</div>}
              <div className="mt-1 flex gap-3 text-xs">
                {e.meet && <a href={e.meet} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline"><Video className="size-3" />Join Meet</a>}
                {e.link && <a href={e.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">Open in Google<ExternalLink className="size-3" /></a>}
              </div>
            </div>
          </div>
        </div>
      ))}
      {day.tasks.length > 0 && <ul className="divide-y">{day.tasks.map((t) => <TaskRow key={t.id} t={t} today={today} onEdit={onEdit} googleOn={googleOn} compact />)}</ul>}
      <div className="flex items-center gap-2 px-5 py-2 text-[11px] text-muted"><ShieldCheck className="size-3.5" />Colleagues only ever see that you're away, never your events or tasks.</div>
    </div>
  );
}
