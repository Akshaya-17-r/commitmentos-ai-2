import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, ListChecks, Mail, Plus } from "lucide-react";
import { get } from "@/lib/api";
import type { Task } from "@/lib/types";
import { cn, dayLabel, isoDay, timeLabel } from "@/lib/utils";
import { Button, Card, CardHeader, Empty, PageHeader, Spinner } from "@/components/ui";
import { MeetingNotesButton } from "@/components/Extras";
import { PRIORITY_DOT, TaskDialog, TaskRow } from "@/components/tasks";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function TasksPage() {
  const q = useQuery({ queryKey: ["tasks", "all"], queryFn: () => get<{ items: Task[]; today: string }>("/tasks?state=all"), refetchInterval: 60_000 });
  const [view, setView] = useState<"calendar" | "list">(() => {
    try { const v = localStorage.getItem("cos.tasksView"); if (v === "list" || v === "calendar") return v; } catch { /* storage off */ }
    return window.matchMedia("(max-width: 767px)").matches ? "list" : "calendar"; // phones start with the list
  });
  const [editing, setEditing] = useState<Task | "new" | null>(null);
  const today = q.data?.today || isoDay(new Date());
  const [selected, setSelected] = useState<string>(today);
  const setV = (v: "calendar" | "list") => { setView(v); localStorage.setItem("cos.tasksView", v); };
  const tasks = q.data?.items || [];

  return (
    <div>
      <PageHeader title="My tasks" description="Everything you need to do: from your work email, your lead, Jira, and what you add yourself."
        action={<div className="flex flex-wrap gap-2">
          <div className="flex rounded-lg border bg-surface p-0.5" role="tablist" aria-label="View">
            <button role="tab" aria-selected={view === "calendar"} onClick={() => setV("calendar")} className={cn("flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm", view === "calendar" ? "bg-primary-soft font-medium text-primary" : "text-muted")}><CalendarDays className="size-4" />Calendar</button>
            <button role="tab" aria-selected={view === "list"} onClick={() => setV("list")} className={cn("flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm", view === "list" ? "bg-primary-soft font-medium text-primary" : "text-muted")}><ListChecks className="size-4" />List</button>
          </div>
          <MeetingNotesButton />
          <Button onClick={() => setEditing("new")}><Plus />Add task</Button>
        </div>} />
      {q.isLoading ? <Spinner /> : q.error ? <Card className="p-5 text-sm text-danger">{(q.error as Error).message}</Card> :
        view === "calendar"
          ? <CalendarView tasks={tasks} today={today} selected={selected} onSelect={setSelected} onEdit={setEditing} />
          : <ListView tasks={tasks} today={today} onEdit={setEditing} />}
      {editing && <TaskDialog task={editing === "new" ? null : editing} defaultDate={editing === "new" && view === "calendar" ? selected : undefined} onClose={() => setEditing(null)} />}
    </div>
  );
}

function CalendarView({ tasks, today, selected, onSelect, onEdit }: { tasks: Task[]; today: string; selected: string; onSelect: (d: string) => void; onEdit: (t: Task) => void }) {
  const [month, setMonth] = useState(() => { const d = new Date(today + "T00:00:00"); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const byDay = useMemo(() => {
    const m: Record<string, Task[]> = {};
    for (const t of tasks) if (t.due_date) (m[t.due_date] ||= []).push(t);
    return m;
  }, [tasks]);
  const cells = useMemo(() => {
    const first = new Date(month);
    const offset = (first.getDay() + 6) % 7;
    const start = new Date(first); start.setDate(1 - offset);
    return Array.from({ length: 42 }, (_, i) => { const d = new Date(start); d.setDate(start.getDate() + i); return d; });
  }, [month]);
  const shift = (n: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + n, 1));
  const dayTasks = byDay[selected] || [];
  const undated = tasks.filter((t) => !t.due_date && t.status !== "done");

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <h2 className="font-semibold">{month.toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</h2>
          <div className="flex items-center gap-1">
            <Button variant="outline" size="sm" onClick={() => { const d = new Date(today + "T00:00:00"); setMonth(new Date(d.getFullYear(), d.getMonth(), 1)); onSelect(today); }}>Today</Button>
            <Button variant="ghost" size="icon" onClick={() => shift(-1)} aria-label="Previous month"><ChevronLeft /></Button>
            <Button variant="ghost" size="icon" onClick={() => shift(1)} aria-label="Next month"><ChevronRight /></Button>
          </div>
        </div>
        <div className="grid grid-cols-7 border-b bg-surface-2 text-center text-xs font-medium text-muted">
          {WEEKDAYS.map((d) => <div key={d} className="py-2">{d}</div>)}
        </div>
        <div className="grid grid-cols-7">
          {cells.map((d) => {
            const iso = isoDay(d);
            const list = byDay[iso] || [];
            const open = list.filter((t) => t.status !== "done");
            const inMonth = d.getMonth() === month.getMonth();
            return (
              <button key={iso} onClick={() => onSelect(iso)} aria-label={`${dayLabel(iso, today)}: ${open.length} open tasks`} aria-pressed={selected === iso}
                className={cn("min-h-24 border-b border-r p-1.5 text-left align-top transition-colors hover:bg-surface-2 [&:nth-child(7n)]:border-r-0",
                  !inMonth && "bg-surface-2/50 text-muted", selected === iso && "bg-primary-soft/60 ring-2 ring-inset ring-primary")}>
                <div className={cn("mb-1 flex size-6 items-center justify-center rounded-full text-xs", iso === today && "bg-primary font-semibold text-primary-fg")}>{d.getDate()}</div>
                <div className="space-y-0.5">
                  {list.slice(0, 3).map((t) => (
                    <div key={t.id} className={cn("flex items-center gap-1 truncate rounded px-1 py-0.5 text-[11px] leading-tight",
                      t.status === "done" ? "text-muted line-through" : t.overdue ? "bg-danger-soft text-danger" : "bg-surface-2")}>
                      <span className={cn("size-1.5 shrink-0 rounded-full", PRIORITY_DOT[t.priority])} />
                      <span className="truncate">{t.due_time ? `${timeLabel(t.due_time)} ` : ""}{t.title}</span>
                    </div>
                  ))}
                  {list.length > 3 && <div className="px-1 text-[11px] text-muted">+{list.length - 3} more</div>}
                </div>
              </button>
            );
          })}
        </div>
      </Card>
      <div className="space-y-6">
        <Card>
          <CardHeader title={dayLabel(selected, today)} description={new Date(selected + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })} />
          {dayTasks.length ? <ul className="divide-y">{dayTasks.map((t) => <TaskRow key={t.id} t={t} today={today} onEdit={onEdit} compact />)}</ul>
            : <Empty icon={CalendarDays} title="Nothing on this day" />}
        </Card>
        {undated.length > 0 && (
          <Card>
            <CardHeader title="No date yet" description="Open tasks without a due date" />
            <ul className="divide-y">{undated.map((t) => <TaskRow key={t.id} t={t} today={today} onEdit={onEdit} compact />)}</ul>
          </Card>
        )}
      </div>
    </div>
  );
}

function ListView({ tasks, today, onEdit }: { tasks: Task[]; today: string; onEdit: (t: Task) => void }) {
  const weekEnd = isoDay(new Date(new Date(today + "T00:00:00").getTime() + 6 * 86400000));
  const open = tasks.filter((t) => t.status !== "done");
  const groups: [string, Task[]][] = [
    ["Overdue", open.filter((t) => t.overdue)],
    ["Today", open.filter((t) => t.due_date === today)],
    ["Next 7 days", open.filter((t) => t.due_date && t.due_date > today && t.due_date <= weekEnd)],
    ["Later", open.filter((t) => t.due_date && t.due_date > weekEnd)],
    ["No date", open.filter((t) => !t.due_date)],
    ["Done recently", tasks.filter((t) => t.status === "done").sort((a, b) => (b.completed_at || "").localeCompare(a.completed_at || "")).slice(0, 15)],
  ];
  if (!tasks.length) return (
    <Card><Empty icon={ListChecks} title="No tasks yet" text="Connect Gmail and the AI will add tasks from your work email, or add one yourself." />
      <div className="pb-8 text-center"><Link to="/email"><Button variant="soft"><Mail />Connect Gmail</Button></Link></div></Card>
  );
  return (
    <div className="space-y-6">
      {groups.filter(([, l]) => l.length).map(([name, list]) => (
        <Card key={name}>
          <CardHeader title={<span className={name === "Overdue" ? "text-danger" : ""}>{name} <span className="font-normal text-muted">· {list.length}</span></span>} />
          <ul className="divide-y">{list.map((t) => <TaskRow key={t.id} t={t} today={today} onEdit={onEdit} />)}</ul>
        </Card>
      ))}
    </div>
  );
}
