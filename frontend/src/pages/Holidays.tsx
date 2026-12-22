import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, PartyPopper, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Holiday } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader, Empty, ErrorText, Field, Input, PageHeader, Spinner } from "@/components/ui";

export default function HolidaysPage() {
  const { user } = useAuth();
  const isHr = user?.role === "hr";
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const [year, setYear] = useState(Number(params.get("year")) || new Date().getFullYear());
  const q = useQuery({ queryKey: ["holidays", year], queryFn: () => get<{ items: Holiday[] }>(`/holidays?year=${year}`) });
  const [f, setF] = useState({ date: "", name: "", optional: false });
  const [error, setError] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["holidays"] }); qc.invalidateQueries({ queryKey: ["calendar"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };
  const add = useMutation({
    mutationFn: () => post<Holiday>("/holidays", { ...f, name: f.name.trim() }),
    onSuccess: (h) => { refresh(); setF({ date: "", name: "", optional: false }); toast.success(`${h.name} added.`); },
    onError: (e) => setError((e as Error).message),
  });
  const remove = useMutation({ mutationFn: (id: string) => api(`/holidays/${id}`, { method: "DELETE" }), onSuccess: () => { refresh(); toast.success("Holiday removed."); }, onError: (e) => toast.error((e as Error).message) });
  const submit = (e: FormEvent) => { e.preventDefault(); setError(""); if (!f.date || f.name.trim().length < 2) return setError("Add a date and a name."); add.mutate(); };
  const todayIso = new Date().toISOString().slice(0, 10);

  return (
    <div>
      <PageHeader title="Holidays" description={isHr ? "The organisation's holiday list. Everyone sees it on their calendar, and leave doesn't count these days." : "Your organisation's holidays."}
        action={<div className="flex items-center gap-1"><Button variant="ghost" size="icon" onClick={() => setYear(year - 1)} aria-label="Previous year"><ChevronLeft /></Button><span className="w-12 text-center font-medium tabular-nums">{year}</span><Button variant="ghost" size="icon" onClick={() => setYear(year + 1)} aria-label="Next year"><ChevronRight /></Button></div>} />
      <div className={isHr ? "grid gap-6 lg:grid-cols-3" : ""}>
        <Card className={isHr ? "lg:col-span-2" : ""}>
          <CardHeader title={`${year}`} description={q.data ? `${q.data.items.length} holidays` : undefined} icon={PartyPopper} />
          {q.isLoading ? <Spinner /> : !q.data?.items.length ? <Empty icon={PartyPopper} title="No holidays added for this year" text={isHr ? "Add them here, or import a whole list from Excel." : "HR hasn't added them yet."} /> : (
            <ul className="divide-y">
              {q.data.items.map((h) => (
                <li key={h.id} className={`flex items-center gap-4 px-5 py-3 ${h.date < todayIso ? "opacity-60" : ""}`}>
                  <div className="w-28 shrink-0"><div className="text-sm font-medium">{fmtDate(h.date)}</div><div className="text-xs text-muted">{h.weekday}</div></div>
                  <div className="flex-1 text-sm">{h.name}</div>
                  {h.optional && <Badge>Optional</Badge>}
                  {isHr && <Button variant="ghost" size="icon" aria-label={`Remove ${h.name}`} onClick={() => confirm(`Remove ${h.name}?`) && remove.mutate(h.id)}><Trash2 /></Button>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {isHr && (
          <Card>
            <CardHeader title="Add a holiday" icon={Plus} />
            <CardBody>
              <form onSubmit={submit} className="space-y-4" noValidate>
                <Field label="Date"><Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></Field>
                <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} maxLength={80} placeholder="Pongal" /></Field>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.optional} onChange={(e) => setF({ ...f, optional: e.target.checked })} className="accent-[var(--color-primary)]" />Optional (restricted) holiday</label>
                <ErrorText>{error}</ErrorText>
                <Button type="submit" loading={add.isPending} className="w-full">Add holiday</Button>
                <p className="text-xs text-muted">Optional holidays show on the calendar but still count as working days for leave.</p>
                <Link to="/import" className="block text-sm text-primary hover:underline">Have the whole list in Excel? Import it</Link>
              </form>
            </CardBody>
          </Card>
        )}
      </div>
    </div>
  );
}
