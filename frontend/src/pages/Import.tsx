import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, History, RotateCcw, Sparkles, Upload } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { cn, fmtDate, fmtDateTime } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader, Empty, ErrorText, PageHeader, type Tone } from "@/components/ui";

type Kind = "auto" | "holidays" | "leave";
type Status = "ready" | "check" | "problem" | "exists" | "added" | "skipped";
interface Row {
  index: number; sheet: string; row: number; status: Status; problems: string[];
  date?: string | null; name?: string | null; optional?: boolean; weekday?: string | null;
  employee_text?: string | null; employee_id?: string | null; start_date?: string | null; end_date?: string | null;
  type?: string; half_day?: boolean; days?: number; reason?: string | null;
}
interface Preview {
  id: string; filename: string; kind: "holidays" | "leave"; status: "preview" | "applied" | "undone"; used_ai: boolean; ai_error: string | null;
  notes: string[]; counts: Record<Status, number>; rows?: Row[]; created_at: string; applied_at?: string | null; added: number; by?: string;
}
const STATUS: Record<Status, [string, Tone]> = {
  ready: ["Ready", "success"], check: ["Check this", "warning"], problem: ["Can't add", "danger"],
  exists: ["Already there", "neutral"], added: ["Added", "primary"], skipped: ["Not added", "neutral"],
};
const TYPE: Record<string, string> = { casual: "Casual", sick: "Sick", earned: "Earned", wfh: "WFH", comp_off: "Comp off", unpaid: "Unpaid", other: "Other" };

function toBase64(file: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",")[1] || "");
    r.onerror = () => rej(new Error("Couldn't read the file."));
    r.readAsDataURL(file);
  });
}

export default function ImportPage() {
  const qc = useQueryClient();
  const [kind, setKind] = useState<Kind>("auto");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const history = useQuery({ queryKey: ["imports"], queryFn: () => get<{ items: Preview[] }>("/imports") });

  const upload = useMutation({
    mutationFn: async (file: File) => {
      if (file.size > 2 * 1024 * 1024) throw new Error("The file is larger than 2 MB.");
      return post<Preview>("/imports", { filename: file.name, content_base64: await toBase64(file), kind });
    },
    onSuccess: (p) => { setPreview(p); setPicked(new Set((p.rows || []).filter((r) => r.status === "ready").map((r) => r.index))); qc.invalidateQueries({ queryKey: ["imports"] }); },
    onError: (e) => setError((e as Error).message),
  });
  const apply = useMutation({
    mutationFn: () => post<Preview>(`/imports/${preview!.id}/apply`, { rows: [...picked] }),
    onSuccess: (p) => {
      setPreview(p); setPicked(new Set());
      ["imports", "holidays", "calendar", "dashboard", "leaves"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      toast.success(`${p.added} ${p.kind === "holidays" ? "holidays" : "leave entries"} added to the calendar.`);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const undo = useMutation({
    mutationFn: (id: string) => post<{ removed: number }>(`/imports/${id}/undo`),
    onSuccess: (r, id) => {
      ["imports", "holidays", "calendar", "dashboard", "leaves"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      if (preview?.id === id) setPreview(null);
      toast.success(`Removed ${r.removed} entries.`);
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const pick = (f?: File | null) => { setError(""); setPreview(null); if (f) upload.mutate(f); };
  const rows = preview?.rows || [];
  const selectable = rows.filter((r) => r.status === "ready" || r.status === "check");
  const toggle = (i: number) => { const n = new Set(picked); if (n.has(i)) n.delete(i); else n.add(i); setPicked(n); };

  return (
    <div>
      <PageHeader title="Import from Excel" description="Upload a holiday list or a leave sheet. The AI reads it, you check the preview, then it goes on everyone's calendar." />

      {!preview || preview.status !== "preview" ? (
        <div className="grid gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardBody className="space-y-4">
              <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="What is in the file">
                {([["auto", "Let the AI decide"], ["holidays", "Holiday list"], ["leave", "Leave sheet"]] as [Kind, string][]).map(([k, l]) => (
                  <button key={k} role="radio" aria-checked={kind === k} onClick={() => setKind(k)}
                    className={cn("rounded-full border px-3 py-1.5 text-sm", kind === k ? "border-primary bg-primary-soft font-medium text-primary" : "text-muted hover:bg-surface-2")}>{l}</button>
                ))}
              </div>
              <button type="button" onClick={() => input.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
                onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files?.[0]); }}
                className={cn("flex w-full flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-12 text-center transition-colors", drag ? "border-primary bg-primary-soft/50" : "hover:bg-surface-2")}>
                {upload.isPending ? <><Sparkles className="size-8 animate-pulse text-primary" /><span className="font-medium">Reading the file…</span><span className="text-sm text-muted">The AI is checking every row. This can take up to a minute.</span></>
                  : <><Upload className="size-8 text-muted" /><span className="font-medium">Drop an Excel or CSV file here, or click to choose</span><span className="text-sm text-muted">.xlsx or .csv, up to 2 MB and 500 rows. Messy sheets are fine.</span></>}
              </button>
              <input ref={input} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
              <ErrorText>{error}</ErrorText>
              {preview?.status === "applied" && (
                <div className="flex flex-wrap items-center gap-3 rounded-lg bg-success-soft px-4 py-3 text-sm text-success">
                  <CheckCircle2 className="size-4" />{preview.added} {preview.kind === "holidays" ? "holidays" : "leave entries"} from {preview.filename} are on the calendar.
                  <Link to={preview.kind === "holidays" ? `/holidays?year=${(preview.rows || []).find((r) => r.status === "added")?.date?.slice(0, 4) || ""}` : "/calendar"} className="font-medium underline">See them</Link>
                  <Button size="sm" variant="outline" className="ml-auto" onClick={() => undo.mutate(preview.id)} loading={undo.isPending}><RotateCcw />Undo</Button>
                </div>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="What the file can look like" icon={FileSpreadsheet} />
            <CardBody className="space-y-3 text-sm text-muted">
              <p><b className="text-fg">Holiday list:</b> a date and a name in each row. Ranges like "31 Oct – 1 Nov", dates in words, and "RH" or "Optional" for restricted holidays all work.</p>
              <p><b className="text-fg">Leave sheet:</b> employee ID, email or name, from and to dates, and optionally the type (CL, SL, EL, WFH, LOP…), half day and reason. Imported leave counts as approved.</p>
              <p>Dates are read day first (03/04 is 3 April). Nothing is saved until you press Add.</p>
              <div className="flex flex-wrap gap-2 pt-1">
                <a href="/api/imports/template?kind=holidays"><Button size="sm" variant="outline"><Download />Holiday template</Button></a>
                <a href="/api/imports/template?kind=leave"><Button size="sm" variant="outline"><Download />Leave template</Button></a>
              </div>
            </CardBody>
          </Card>
        </div>
      ) : (
        <Card>
          <div className="flex flex-wrap items-start gap-3 border-b px-5 py-4">
            <div className="min-w-0 flex-1">
              <h2 className="font-semibold">{preview.filename} <span className="font-normal text-muted">· {preview.kind === "holidays" ? "Holiday list" : "Leave sheet"}</span></h2>
              <div className="mt-1 flex flex-wrap gap-1.5 text-xs">
                {(["ready", "check", "problem", "exists"] as Status[]).filter((s) => preview.counts[s]).map((s) => <Badge key={s} tone={STATUS[s][1]}>{preview.counts[s]} {STATUS[s][0].toLowerCase()}</Badge>)}
              </div>
            </div>
            <Button variant="ghost" onClick={() => setPreview(null)}>Choose another file</Button>
            <Button onClick={() => apply.mutate()} loading={apply.isPending} disabled={!picked.size}>Add {picked.size} to calendar</Button>
          </div>
          {(preview.used_ai || preview.ai_error || preview.notes.length > 0) && (
            <div className="space-y-1 border-b bg-surface-2/60 px-5 py-3 text-sm">
              {preview.used_ai ? <div className="flex gap-2"><Sparkles className="mt-0.5 size-4 shrink-0 text-primary" />Read by the AI, then every date and name was checked again. Rows marked "Check this" are where the AI and the sheet don't clearly agree; tick them only if they look right.</div>
                : <div className="flex gap-2"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />Read without the AI{preview.ai_error ? ` (${preview.ai_error})` : ""}. Columns were found by their headings.</div>}
              {preview.notes.map((n, i) => <div key={i} className="pl-6 text-muted">• {n}</div>)}
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-surface-2 text-left text-xs text-muted">
                <tr>
                  <th className="w-10 px-4 py-2"><input type="checkbox" aria-label="Select all ready rows" className="accent-[var(--color-primary)]"
                    checked={selectable.length > 0 && selectable.every((r) => picked.has(r.index))}
                    onChange={(e) => setPicked(e.target.checked ? new Set(selectable.map((r) => r.index)) : new Set())} /></th>
                  <th className="px-2 py-2 font-medium">Row</th>
                  {preview.kind === "holidays" ? <><th className="px-3 py-2 font-medium">Date</th><th className="px-3 py-2 font-medium">Holiday</th></>
                    : <><th className="px-3 py-2 font-medium">Employee</th><th className="px-3 py-2 font-medium">Dates</th><th className="px-3 py-2 font-medium">Type</th><th className="px-3 py-2 font-medium">Reason</th></>}
                  <th className="px-3 py-2 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {rows.map((r) => {
                  const can = r.status === "ready" || r.status === "check";
                  return (
                    <tr key={r.index} className={cn(!can && "text-muted")}>
                      <td className="px-4 py-2.5"><input type="checkbox" disabled={!can} checked={picked.has(r.index)} onChange={() => toggle(r.index)} aria-label={`Include row ${r.row}`} className="accent-[var(--color-primary)]" /></td>
                      <td className="px-2 text-xs text-muted">{r.sheet !== "Sheet1" && r.sheet !== "CSV" ? `${r.sheet} ` : ""}#{r.row}</td>
                      {preview.kind === "holidays" ? (<>
                        <td className="whitespace-nowrap px-3">{r.date ? `${fmtDate(r.date)} · ${r.weekday}` : "—"}</td>
                        <td className="px-3">{r.name || "—"}{r.optional && <Badge className="ml-2">Optional</Badge>}</td>
                      </>) : (<>
                        <td className="px-3">{r.name ? <>{r.name} <span className="text-xs text-muted">{r.employee_id}</span></> : <span className="text-danger">{r.employee_text || "—"}</span>}</td>
                        <td className="whitespace-nowrap px-3">{r.start_date ? (r.start_date === r.end_date ? fmtDate(r.start_date) : `${fmtDate(r.start_date)} – ${fmtDate(r.end_date)}`) : "—"}{r.days ? <span className="text-xs text-muted"> · {r.days}d</span> : null}</td>
                        <td className="px-3">{TYPE[r.type || "other"]}{r.half_day ? " (half)" : ""}</td>
                        <td className="max-w-56 truncate px-3 text-muted">{r.reason || "—"}</td>
                      </>)}
                      <td className="px-3 py-2"><Badge tone={STATUS[r.status][1]}>{STATUS[r.status][0]}</Badge>{r.problems.map((p, i) => <div key={i} className="mt-0.5 text-xs text-muted">{p}</div>)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {!rows.length && <Empty icon={FileSpreadsheet} title="No rows found" text="Check that the file has a date in each row." />}
        </Card>
      )}

      <Card className="mt-6">
        <CardHeader title="Earlier imports" icon={History} />
        <HistoryList items={history.data?.items || []} onUndo={(id) => confirm("Remove everything this file added?") && undo.mutate(id)} />
      </Card>
    </div>
  );
}

function HistoryList({ items, onUndo }: { items: Preview[]; onUndo: (id: string) => void }) {
  const shown = useMemo(() => items.filter((i) => i.status !== "preview"), [items]);
  if (!shown.length) return <Empty icon={History} title="No files imported yet" />;
  return (
    <ul className="divide-y">
      {shown.map((i) => (
        <li key={i.id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
          <FileSpreadsheet className="size-4 text-muted" />
          <div className="min-w-0 flex-1"><div className="font-medium">{i.filename}</div>
            <div className="text-xs text-muted">{i.kind === "holidays" ? "Holiday list" : "Leave sheet"} · {i.added} added · {fmtDateTime(i.applied_at)}{i.by ? ` by ${i.by}` : ""}{i.used_ai ? " · read by AI" : ""}</div></div>
          {i.status === "undone" ? <Badge>Undone</Badge> : <Button size="sm" variant="ghost" onClick={() => onUndo(i.id)}><RotateCcw />Undo</Button>}
        </li>
      ))}
    </ul>
  );
}
