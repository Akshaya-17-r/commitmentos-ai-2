import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Check, Loader2, RotateCcw, ShieldCheck, Sparkles, X } from "lucide-react";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { Button, Card, PageHeader } from "@/components/ui";

interface Action { id: string; kind: string; summary: string; state?: "pending" | "done" | "cancelled" | "error"; result?: string; link?: string }
interface Msg { role: "user" | "assistant"; text: string; actions?: Action[] }

const SUGGEST: Record<string, string[]> = {
  employee: ["What's due this week?", "Who's away on Friday?", "How many leave days have I taken this year?", "Find 30 minutes with my team lead tomorrow"],
  team_lead: ["How is my team doing?", "Who's overloaded right now?", "How's the current sprint going?", "Who's away next week?"],
  manager: ["Which team has the most overdue work?", "Who's away next week?", "How are the active sprints going?", "What's due today for me?"],
  hr: ["Who's on leave this week?", "What are the next holidays?", "What's due this week for me?", "Find an hour with the managers on Thursday"],
};

function load(): Msg[] {
  try { return JSON.parse(sessionStorage.getItem("cos.chat") || "[]"); } catch { return []; }
}

export default function AssistantPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["assistant-status"], queryFn: () => get<{ configured: boolean }>("/assistant/status") });
  const [msgs, setMsgs] = useState<Msg[]>(load);
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { try { sessionStorage.setItem("cos.chat", JSON.stringify(msgs.slice(-40))); } catch { /* ignore */ } end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);

  const send = useMutation({
    mutationFn: (history: Msg[]) => post<{ reply: string; actions: Action[] }>("/assistant/chat", { messages: history.slice(-20).map((m) => ({ role: m.role, text: m.text })) }),
    onSuccess: (r) => setMsgs((m) => [...m, { role: "assistant", text: r.reply, actions: r.actions.map((a) => ({ ...a, state: "pending" })) }]),
    onError: (e) => setMsgs((m) => [...m, { role: "assistant", text: `⚠️ ${(e as Error).message}` }]),
  });
  const ask = (q: string) => {
    const t = q.trim();
    if (!t || send.isPending) return;
    const next = [...msgs, { role: "user" as const, text: t }];
    setMsgs(next); setText(""); send.mutate(next);
  };
  const submit = (e: FormEvent) => { e.preventDefault(); ask(text); };
  const setAction = (id: string, patch: Partial<Action>) => setMsgs((m) => m.map((x) => ({ ...x, actions: x.actions?.map((a) => (a.id === id ? { ...a, ...patch } : a)) })));

  const confirmAction = async (a: Action, force = false) => {
    try {
      const r = await post<{ done: boolean; message?: string; error?: string; needs_confirm?: boolean; link?: string }>(`/assistant/actions/${a.id}/confirm`, { force });
      if (r.needs_confirm) {
        if (confirm(`${r.message}\n\nGo ahead anyway?`)) return confirmAction(a, true);
        return setAction(a.id, { state: "error", result: "Not done. Ask me for another time." });
      }
      if (r.done) { setAction(a.id, { state: "done", result: r.message, link: r.link }); ["tasks", "leaves", "calendar", "dashboard", "delegation", "meetings"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); }
      else setAction(a.id, { state: "error", result: r.error || "That couldn't be done." });
    } catch (e) { setAction(a.id, { state: "error", result: (e as Error).message }); }
  };
  const cancelAction = (a: Action) => { post(`/assistant/actions/${a.id}/cancel`).catch(() => {}); setAction(a.id, { state: "cancelled", result: "Cancelled." }); };

  return (
    <div className="flex h-[calc(100vh-8.5rem)] flex-col">
      <PageHeader title="Assistant" description="Ask in plain words about your tasks, calendar, leave and team. It reads only what you can already see, and asks before changing anything."
        action={msgs.length ? <Button variant="ghost" size="sm" onClick={() => setMsgs([])}><RotateCcw />New chat</Button> : undefined} />
      <Card className="flex min-h-0 flex-1 flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-5" aria-live="polite">
          {st.data && !st.data.configured && <p className="rounded-lg bg-warning-soft px-4 py-3 text-sm">The assistant needs a Gemini API key in backend/.env. Everything else works without it.</p>}
          {!msgs.length && (
            <div className="mx-auto max-w-xl py-8 text-center">
              <Sparkles className="mx-auto size-8 text-primary" />
              <h2 className="mt-3 text-lg font-semibold">Hi {user?.name.split(" ")[0]}, what do you need?</h2>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {(SUGGEST[user?.role || "employee"] || SUGGEST.employee).map((q) => (
                  <button key={q} onClick={() => ask(q)} className="rounded-full border px-3 py-1.5 text-sm hover:bg-surface-2">{q}</button>
                ))}
              </div>
              <p className="mt-6 inline-flex items-center gap-1.5 text-xs text-muted"><ShieldCheck className="size-3.5" />It can add tasks, apply for leave, assign work or book meetings, but only after you press Confirm.</p>
            </div>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={cn("flex", m.role === "user" ? "justify-end" : "justify-start")}>
              <div className={cn("max-w-[85%] space-y-2", m.role === "user" && "text-right")}>
                <div className={cn("inline-block whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-left text-sm", m.role === "user" ? "bg-primary text-primary-fg" : "bg-surface-2")}>{m.text}</div>
                {m.actions?.map((a) => (
                  <div key={a.id} className="rounded-xl border bg-surface p-3 text-left text-sm shadow-sm">
                    <div className="font-medium">{a.summary}</div>
                    {a.state === "pending" ? (
                      <div className="mt-2 flex gap-2">
                        <Button size="sm" onClick={() => confirmAction(a)}><Check />Confirm</Button>
                        <Button size="sm" variant="outline" onClick={() => cancelAction(a)}><X />Cancel</Button>
                      </div>
                    ) : (
                      <div className={cn("mt-1 text-xs", a.state === "done" ? "text-success" : a.state === "error" ? "text-danger" : "text-muted")}>
                        {a.result}{a.link && a.state === "done" && <> <Link to={a.link} className="text-primary underline">Open</Link></>}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}
          {send.isPending && <div className="flex items-center gap-2 text-sm text-muted"><Loader2 className="size-4 animate-spin" />Looking that up…</div>}
          <div ref={end} />
        </div>
        <form onSubmit={submit} className="flex gap-2 border-t p-3">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask about your tasks, calendar, leave or team…" aria-label="Message" maxLength={4000}
            className="h-11 flex-1 rounded-xl border bg-surface px-4 text-sm focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/30" />
          <Button type="submit" size="lg" disabled={!text.trim() || send.isPending} aria-label="Send"><ArrowUp /></Button>
        </form>
      </Card>
    </div>
  );
}
