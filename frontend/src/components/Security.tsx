import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import QRCode from "qrcode";
import { Download, KeyRound, LaptopMinimal, LogOut, ShieldCheck, Smartphone } from "lucide-react";
import { toast } from "sonner";
import { api, get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/utils";
import { Badge, Button, Card, CardBody, CardHeader, ErrorText, Field, Input } from "@/components/ui";

/** Six-digit code box that works with phone keyboards and paste. */
export function CodeInput({ value, onChange, autoFocus }: { value: string; onChange: (v: string) => void; autoFocus?: boolean }) {
  return <Input aria-label="6-digit code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} autoFocus={autoFocus} value={value}
    onChange={(e) => onChange(e.target.value.replace(/[^\d ]/g, ""))} placeholder="123 456" className="text-center text-lg tracking-[0.3em] tabular-nums" />;
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const save = () => {
    const blob = new Blob([`CommitmentOS recovery codes\nEach works once, if you lose your phone.\n\n${codes.join("\n")}\n`], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = "CommitmentOS recovery codes.txt"; a.click(); URL.revokeObjectURL(a.href);
  };
  return (
    <div className="space-y-3">
      <p className="text-sm">Keep these somewhere safe. Each one signs you in once if you lose your phone. <strong>They won't be shown again.</strong></p>
      <ul className="grid grid-cols-2 gap-2 rounded-lg border bg-surface-2 p-3 font-mono text-sm">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
      <div className="flex gap-2"><Button variant="outline" onClick={save}><Download />Download</Button>
        <Button variant="outline" onClick={() => { navigator.clipboard.writeText(codes.join("\n")); toast.success("Copied."); }}>Copy</Button>
        <Button className="ml-auto" onClick={onDone}>I've saved them</Button></div>
    </div>
  );
}

/** Turn on two-step sign-in: scan, confirm a code, save recovery codes. */
export function TwoFactorSetup({ onDone }: { onDone: () => void }) {
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [qr, setQr] = useState("");
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState("");
  const start = useMutation({ mutationFn: () => post<{ secret: string; uri: string }>("/auth/2fa/setup"), onSuccess: setSetup, onError: (e) => setError((e as Error).message) });
  const enable = useMutation({ mutationFn: () => post<{ recovery_codes: string[] }>("/auth/2fa/enable", { code }), onSuccess: (r) => setCodes(r.recovery_codes), onError: (e) => setError((e as Error).message) });
  useEffect(() => { if (setup) QRCode.toDataURL(setup.uri, { margin: 1, width: 200 }).then(setQr); }, [setup]);
  if (codes) return <RecoveryCodes codes={codes} onDone={onDone} />;
  if (!setup) return (
    <div className="space-y-3 text-sm">
      <p className="text-muted">You'll need an authenticator app on your phone: Google Authenticator, Microsoft Authenticator, or any app that scans a sign-in QR code.</p>
      <ErrorText>{error}</ErrorText>
      <Button onClick={() => start.mutate()} loading={start.isPending}><Smartphone />Set up with my phone</Button>
    </div>
  );
  return (
    <form onSubmit={(e: FormEvent) => { e.preventDefault(); setError(""); enable.mutate(); }} className="space-y-4">
      <div className="flex flex-wrap items-start gap-5">
        {qr ? <img src={qr} alt="QR code to scan with your authenticator app" className="size-44 rounded-lg border bg-white p-1" /> : <div className="size-44 rounded-lg border" />}
        <ol className="min-w-56 flex-1 list-decimal space-y-2 pl-5 text-sm">
          <li>In your authenticator app, add an account and scan this code.</li>
          <li>Can't scan? Type this key instead: <code className="block break-all rounded bg-surface-2 px-2 py-1 font-mono text-xs">{setup.secret}</code></li>
          <li>Type the 6 digits the app shows.</li>
        </ol>
      </div>
      <Field label="Code from the app"><CodeInput value={code} onChange={setCode} autoFocus /></Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" loading={enable.isPending} disabled={code.replace(/\D/g, "").length !== 6}>Turn on</Button>
    </form>
  );
}

/** The second sign-in step. */
export function TwoFactorStep({ onBack }: { onBack: () => void }) {
  const { setUser } = useAuth();
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setError(""); setBusy(true);
    try {
      const u = await post<Parameters<typeof setUser>[0] & { recovery_left?: number }>("/auth/2fa/verify", recovery ? { recovery_code: code } : { code });
      if (u && typeof u.recovery_left === "number") toast(`Recovery code used. ${u.recovery_left} left — make new ones on My profile.`);
      setUser(u);
    } catch (err) { setError((err as Error).message); if ((err as { status?: number }).status === 429) setTimeout(onBack, 1500); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      {recovery
        ? <Field label="Recovery code"><Input autoFocus value={code} onChange={(e) => setCode(e.target.value)} placeholder="abcd-efgh" autoComplete="off" /></Field>
        : <Field label="6-digit code from your authenticator app"><CodeInput value={code} onChange={setCode} autoFocus /></Field>}
      <ErrorText>{error}</ErrorText>
      <Button type="submit" className="w-full" size="lg" loading={busy} disabled={recovery ? code.length < 8 : code.replace(/\D/g, "").length !== 6}>Verify</Button>
      <div className="flex justify-between text-xs text-muted">
        <button type="button" onClick={() => { setRecovery(!recovery); setCode(""); setError(""); }} className="hover:text-fg">{recovery ? "Use the app instead" : "Lost your phone? Use a recovery code"}</button>
        <button type="button" onClick={onBack} className="hover:text-fg">Back</button>
      </div>
    </form>
  );
}

interface TfStatus { enabled: boolean; required: boolean; enabled_at: string | null; recovery_left: number }

export function SecurityCards() {
  const qc = useQueryClient();
  const { refresh } = useAuth();
  const st = useQuery({ queryKey: ["2fa"], queryFn: () => get<TfStatus>("/auth/2fa") });
  const ses = useQuery({ queryKey: ["sessions"], queryFn: () => get<{ items: { id: string; device: string; ip: string; created_at: string; last_seen_at: string; current: boolean }[] }>("/auth/sessions") });
  const [mode, setMode] = useState<"" | "setup" | "off" | "codes">("");
  const [pw, setPw] = useState(""); const [code, setCode] = useState(""); const [codes, setCodes] = useState<string[] | null>(null); const [error, setError] = useState("");
  const done = () => { setMode(""); setPw(""); setCode(""); setCodes(null); setError(""); qc.invalidateQueries({ queryKey: ["2fa"] }); refresh(); };
  const off = useMutation({ mutationFn: () => post("/auth/2fa/disable", { password: pw, code }), onSuccess: () => { toast.success("Two-step sign-in is off."); done(); }, onError: (e) => setError((e as Error).message) });
  const newCodes = useMutation({ mutationFn: () => post<{ recovery_codes: string[] }>("/auth/2fa/recovery-codes", { code }), onSuccess: (r) => setCodes(r.recovery_codes), onError: (e) => setError((e as Error).message) });
  const end = useMutation({ mutationFn: (id: string) => api(`/auth/sessions/${id}`, { method: "DELETE" }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["sessions"] }); toast.success("Signed out there."); } });
  const others = useMutation({ mutationFn: () => post<{ ended: number }>("/auth/sessions/sign-out-others"), onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["sessions"] }); toast.success(`Signed out of ${r.ended} other place${r.ended === 1 ? "" : "s"}.`); } });
  const t = st.data;
  return (
    <>
      <Card className="lg:col-span-5">
        <CardHeader title="Two-step sign-in" icon={ShieldCheck} description="After your password, a 6-digit code from your phone. Someone who learns your password still can't get in."
          action={t && (t.enabled ? <Badge tone="success">On</Badge> : t.required ? <Badge tone="danger">Required</Badge> : <Badge tone="neutral">Off</Badge>)} />
        <CardBody>
          {mode === "setup" ? <TwoFactorSetup onDone={() => { toast.success("Two-step sign-in is on."); done(); }} />
            : codes ? <RecoveryCodes codes={codes} onDone={done} />
            : mode === "off" || mode === "codes" ? (
              <form onSubmit={(e) => { e.preventDefault(); setError(""); if (mode === "off") off.mutate(); else newCodes.mutate(); }} className="max-w-sm space-y-3">
                {mode === "off" && <Field label="Your password"><Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" /></Field>}
                <Field label="Code from your app"><CodeInput value={code} onChange={setCode} /></Field>
                <ErrorText>{error}</ErrorText>
                <div className="flex gap-2"><Button type="submit" variant={mode === "off" ? "danger" : "default"} loading={off.isPending || newCodes.isPending}>{mode === "off" ? "Turn off" : "Make new codes"}</Button>
                  <Button type="button" variant="ghost" onClick={done}>Cancel</Button></div>
              </form>
            ) : t?.enabled ? (
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <span className="text-muted">On since {fmtDateTime(t.enabled_at)}. {t.recovery_left} recovery code{t.recovery_left === 1 ? "" : "s"} left.</span>
                <Button size="sm" variant="outline" onClick={() => setMode("codes")}><KeyRound />New recovery codes</Button>
                {!t.required && <Button size="sm" variant="ghost" onClick={() => setMode("off")}>Turn off</Button>}
                {t.required && <span className="text-xs text-muted">Required for your role. New phone? Ask HR to reset it.</span>}
              </div>
            ) : <Button onClick={() => setMode("setup")}><Smartphone />Turn on</Button>}
        </CardBody>
      </Card>
      <Card className="lg:col-span-5">
        <CardHeader title="Where you're signed in" icon={LaptopMinimal}
          action={(ses.data?.items.length || 0) > 1 && <Button size="sm" variant="outline" onClick={() => others.mutate()} loading={others.isPending}><LogOut />Sign out everywhere else</Button>} />
        <ul className="divide-y">{ses.data?.items.map((s) => (
          <li key={s.id} className="flex items-center gap-3 px-5 py-2.5 text-sm">
            <span className="flex-1"><span className="font-medium">{s.device}</span> <span className="text-muted">· {s.ip} · active {fmtDateTime(s.last_seen_at)}</span></span>
            {s.current ? <Badge tone="success">This browser</Badge> : <Button size="sm" variant="ghost" onClick={() => end.mutate(s.id)}>Sign out</Button>}
          </li>))}</ul>
      </Card>
      <Card className="lg:col-span-5">
        <CardHeader title="Your data" icon={Download} description="Everything CommitmentOS holds about you, as JSON files in a .zip. Passwords, tokens and two-step secrets are never included." />
        <CardBody><a href="/api/me/export" className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-surface px-3 text-sm font-medium hover:bg-surface-2"><Download className="size-4" />Download my data</a></CardBody>
      </Card>
    </>
  );
}
