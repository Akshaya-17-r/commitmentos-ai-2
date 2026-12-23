import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Check, ExternalLink, HelpCircle, Search, Send, Users, Video, X } from "lucide-react";
import { toast } from "sonner";
import { api, get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { User } from "@/lib/types";
import { cn, dayLabel, isoDay, timeLabel } from "@/lib/utils";
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Empty, ErrorText, Field, Input, PageHeader, Select, Spinner } from "@/components/ui";

type State = "free" | "busy" | "leave" | "unknown";
interface Slot { date: string; start: string; end: string; required_busy: number; optional_busy: number; unknown: number; people: { id: string; state: State }[] }
interface Suggest { slots: Slot[]; people: { id: string; name: string; required: boolean; calendar: boolean }[]; holidays: { date: string; name: string }[]; all_free: boolean }
interface Meeting {
  id: string; title: string; agenda: string | null; date: string; start: string; end: string; duration: number; organizer_name: string; mine: boolean;
  meet: string | null; link: string | null; location: string | null; google_invites: boolean; my_response: string | null;
  attendees: { id: string; name: string; required: boolean; response: string | null }[];
}
const DOT: Record<State, string> = { free: "bg-success", busy: "bg-danger", leave: "bg-warning", unknown: "bg-muted/40" };
const STATE_LABEL: Record<State, string> = { free: "free", busy: "busy", leave: "on leave", unknown: "calendar not connected" };

export default function MeetingsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const dir = useQuery({ queryKey: ["people", ""], queryFn: () => get<{ items: User[] }>("/people") });
  const colleagues = (dir.data?.items || []).filter((u) => u.id !== user?.id);
  const [chosen, setChosen] = useState<Record<string, "required" | "optional">>({});
  const [q, setQ] = useState("");
  const todayIso = isoDay(new Date());
  const [f, setF] = useState({ title: "", agenda: "", duration: 30, start: todayIso, end: isoDay(new Date(Date.now() + 6 * 86400000)), add_meet: true, video: "meet" as "meet" | "zoom" | "none", location: "" });
  const extras = useQuery({ queryKey: ["extras"], queryFn: () => get<{ zoom: boolean }>("/integrations/available") });
  const [result, setResult] = useState<Suggest | null>(null);
  const [pick, setPick] = useState<Slot | null>(null);
  const [error, setError] = useState("");
  const ids = (k: "required" | "optional") => Object.entries(chosen).filter(([, v]) => v === k).map(([id]) => id);
  const filtered = useMemo(() => colleagues.filter((u) => !q || `${u.name} ${u.employee_id} ${u.department}`.toLowerCase().includes(q.toLowerCase())), [colleagues, q]);

  const find = useMutation({
    mutationFn: () => post<Suggest>("/meetings/suggest", { required: ids("required"), optional: ids("optional"), duration: f.duration, start: f.start, end: f.end }),
    onSuccess: (r) => { setResult(r); setPick(r.slots[0] && r.slots[0].required_busy === 0 ? r.slots[0] : null); },
    onError: (e) => setError((e as Error).message),
  });
  const book = useMutation({
    mutationFn: async (force: boolean) => post<{ meeting?: Meeting; note?: string | null; needs_confirm?: boolean; message?: string; clashes?: { name: string; state: string }[] }>("/meetings", {
      title: f.title.trim(), agenda: f.agenda.trim(), required: ids("required"), optional: ids("optional"), date: pick!.date, start: pick!.start,
      duration: f.duration, add_meet: f.video === "meet", video: f.video, location: f.location.trim(), force,
    }),
    onSuccess: (r) => {
      if (r.needs_confirm) {
        const who = (r.clashes || []).map((c) => `• ${c.name} (${c.state === "leave" ? "on leave" : "busy"})`).join("\n");
        if (confirm(`${r.message}\n${who}\n\nSend the invites anyway?`)) book.mutate(true);
        else find.mutate();
        return;
      }
      toast.success(r.meeting?.google_invites ? "Invites sent from your Google Calendar." : "Meeting booked. Everyone was told in CommitmentOS.");
      if (r.note) toast(r.note, { duration: 8000 });
      setResult(null); setPick(null); setChosen({}); setF({ ...f, title: "", agenda: "", location: "" });
      ["meetings", "calendar", "dashboard"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const findTimes = () => {
    setError("");
    if (!ids("required").length && !ids("optional").length) return setError("Add at least one person.");
    if (!ids("required").length) return setError("Make at least one person required.");
    find.mutate();
  };
  const names = Object.fromEntries((result?.people || []).map((p) => [p.id, p.name]));

  return (
    <div>
      <PageHeader title="Meetings" description="Find a time that works for everyone. Only free or busy is used, never what's in someone's calendar. Nothing is sent until you press Send invites." />
      <div className="grid gap-6 xl:grid-cols-[400px_1fr]">
        <Card>
          <CardHeader title="Who and how long" icon={Users} />
          <CardBody className="space-y-4">
            <div className="relative"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" /><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search people" className="pl-9" aria-label="Search people" /></div>
            <div className="max-h-56 space-y-1 overflow-y-auto">
              {dir.isLoading ? <Spinner /> : filtered.map((u) => {
                const st = chosen[u.id];
                return (
                  <div key={u.id} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-surface-2">
                    <Avatar name={u.name} className="size-7" />
                    <div className="min-w-0 flex-1"><div className="truncate">{u.name}</div><div className="truncate text-xs text-muted">{u.designation}</div></div>
                    <Select aria-label={`${u.name}: invite`} value={st || ""} onChange={(e) => { const v = e.target.value as "required" | "optional" | ""; const n = { ...chosen }; if (v) n[u.id] = v; else delete n[u.id]; setChosen(n); setResult(null); }} className="h-8 w-32 text-xs">
                      <option value="">Not invited</option><option value="required">Required</option><option value="optional">Optional</option>
                    </Select>
                  </div>
                );
              })}
            </div>
            <div className="grid grid-cols-3 gap-3">
              <Field label="Length"><Select value={f.duration} onChange={(e) => setF({ ...f, duration: Number(e.target.value) })}>{[15, 30, 45, 60, 90, 120].map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}</Select></Field>
              <Field label="From"><Input type="date" value={f.start} min={todayIso} onChange={(e) => setF({ ...f, start: e.target.value })} /></Field>
              <Field label="To"><Input type="date" value={f.end} min={f.start} onChange={(e) => setF({ ...f, end: e.target.value })} /></Field>
            </div>
            <ErrorText>{error}</ErrorText>
            <Button className="w-full" onClick={findTimes} loading={find.isPending}><CalendarClock />Find times</Button>
            <p className="text-xs text-muted">You're always included. Times are inside working hours on weekdays, skipping holidays.</p>
          </CardBody>
        </Card>

        <div className="space-y-6">
          {result && (
            <Card>
              <CardHeader title={result.all_free ? "Times when everyone required is free" : "No time fits everyone; these come closest"} icon={CalendarClock}
                description={result.people.filter((p) => !p.calendar).length ? `No calendar for ${result.people.filter((p) => !p.calendar).map((p) => p.name).join(", ")}: only their leave and meetings booked here are known.` : undefined} />
              {!result.slots.length ? <Empty icon={CalendarClock} title="No times in this range" text="Try more days or a shorter meeting." /> : (
                <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3">
                  {result.slots.map((s) => (
                    <button key={s.date + s.start} onClick={() => setPick(s)} aria-pressed={pick === s}
                      className={cn("rounded-xl border p-3 text-left transition-colors hover:bg-surface-2", pick === s && "border-primary bg-primary-soft/50 ring-2 ring-primary/30")}>
                      <div className="text-sm font-semibold">{dayLabel(s.date)}</div>
                      <div className="text-sm">{timeLabel(s.start)} – {timeLabel(s.end)}</div>
                      <div className="mt-2 flex flex-wrap gap-1">
                        {s.people.map((p) => <span key={p.id} title={`${names[p.id]}: ${STATE_LABEL[p.state]}`} className={cn("size-2.5 rounded-full", DOT[p.state])} />)}
                      </div>
                      <div className="mt-1 text-xs text-muted">{s.required_busy ? `${s.required_busy} required busy` : "All required free"}{s.optional_busy ? ` · ${s.optional_busy} optional busy` : ""}</div>
                    </button>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap gap-3 border-t px-5 py-2 text-xs text-muted">{(Object.keys(DOT) as State[]).map((k) => <span key={k} className="inline-flex items-center gap-1"><span className={cn("size-2 rounded-full", DOT[k])} />{STATE_LABEL[k]}</span>)}</div>
            </Card>
          )}
          {pick && (
            <Card>
              <CardHeader title={`${dayLabel(pick.date)}, ${timeLabel(pick.start)} – ${timeLabel(pick.end)}`} description="Check the details, then send the invites." icon={Send} />
              <CardBody className="space-y-4">
                <ul className="flex flex-wrap gap-2 text-xs">{pick.people.map((p) => <li key={p.id}><Badge tone={p.state === "free" ? "success" : p.state === "unknown" ? "neutral" : "danger"}>{names[p.id]} · {STATE_LABEL[p.state]}</Badge></li>)}</ul>
                <Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} maxLength={120} placeholder="Sprint 25 planning" /></Field>
                <Field label="Agenda (optional)"><Input value={f.agenda} onChange={(e) => setF({ ...f, agenda: e.target.value })} maxLength={1000} placeholder="Backlog, capacity, risks" /></Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Room (optional)"><Input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} maxLength={200} placeholder="Room 4" /></Field>
                  <Field label="Video call"><Select value={f.video} onChange={(e) => setF({ ...f, video: e.target.value as typeof f.video })}>
                    <option value="meet">Google Meet</option>{extras.data?.zoom && <option value="zoom">Zoom</option>}<option value="none">No video link</option></Select></Field>
                </div>
                <div className="flex justify-end gap-2">
                  <Button variant="outline" onClick={() => setPick(null)}>Back</Button>
                  <Button onClick={() => f.title.trim().length < 2 ? toast.error("Give the meeting a title.") : book.mutate(false)} loading={book.isPending}><Send />Send invites</Button>
                </div>
              </CardBody>
            </Card>
          )}
          <MeetingList />
        </div>
      </div>
    </div>
  );
}

function MeetingList() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["meetings"], queryFn: () => get<{ items: Meeting[] }>("/meetings") });
  const respond = useMutation({ mutationFn: ({ id, response }: { id: string; response: string }) => post(`/meetings/${id}/respond`, { response }), onSuccess: () => qc.invalidateQueries({ queryKey: ["meetings"] }), onError: (e) => toast.error((e as Error).message) });
  const cancel = useMutation({
    mutationFn: (id: string) => api<{ note: string | null }>(`/meetings/${id}`, { method: "DELETE" }),
    onSuccess: (r) => { ["meetings", "calendar", "dashboard"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); toast.success("Cancelled. Everyone was told."); if (r.note) toast(r.note); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card>
      <CardHeader title="Upcoming meetings" icon={CalendarClock} />
      {q.isLoading ? <Spinner /> : !q.data?.items.length ? <Empty icon={CalendarClock} title="No meetings booked here yet" /> : (
        <ul className="divide-y">
          {q.data.items.map((m) => (
            <li key={m.id} className="flex flex-wrap items-start gap-3 px-5 py-3">
              <div className="w-24 shrink-0 text-sm"><div className="font-medium">{dayLabel(m.date)}</div><div className="text-muted">{timeLabel(m.start)}</div></div>
              <div className="min-w-0 flex-1">
                <div className="font-medium">{m.title}</div>
                <div className="text-xs text-muted">{m.mine ? "You organised" : `From ${m.organizer_name}`} · {m.duration} min{m.location ? ` · ${m.location}` : ""} · {m.attendees.map((a) => `${a.name}${a.response === "yes" ? " ✓" : a.response === "no" ? " ✗" : a.response === "maybe" ? " ?" : ""}`).join(", ")}</div>
                {m.agenda && <div className="mt-0.5 text-sm text-muted">{m.agenda}</div>}
                <div className="mt-1 flex flex-wrap gap-3 text-xs">
                  {m.meet && <a href={m.meet} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline"><Video className="size-3" />{(m as Meeting & { video?: string }).video === "zoom" ? "Join Zoom" : "Join Meet"}</a>}
                  {m.link && <a href={m.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">Open in Google<ExternalLink className="size-3" /></a>}
                  {!m.google_invites && <span className="text-muted">Not in Google Calendar</span>}
                </div>
              </div>
              {m.mine ? (
                <Button size="sm" variant="ghost" onClick={() => confirm(`Cancel "${m.title}"? Everyone will be told.`) && cancel.mutate(m.id)}>Cancel</Button>
              ) : (
                <div className="flex gap-1" role="group" aria-label="Will you attend?">
                  {([["yes", Check, "Yes"], ["maybe", HelpCircle, "Maybe"], ["no", X, "No"]] as const).map(([v, Icon, l]) => (
                    <Button key={v} size="sm" variant={m.my_response === v ? "default" : "outline"} onClick={() => respond.mutate({ id: m.id, response: v })}><Icon />{l}</Button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
