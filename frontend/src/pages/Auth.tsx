import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Eye, EyeOff, KeyRound, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TwoFactorSetup, TwoFactorStep } from "@/components/Security";
import type { User } from "@/lib/types";
import { Button, ErrorText, Field, Input } from "@/components/ui";

function useServerProblem() {
  // The website often opens a few seconds before the API has started (start.bat opens both at once),
  // so keep checking every 3 seconds and clear the message by itself once the server answers.
  const [problem, setProblem] = useState("");
  const { refresh } = useAuth();
  useEffect(() => {
    let stop = false, timer: ReturnType<typeof setTimeout> | undefined, wasDown = false;
    const check = () => {
      get<{ ok: boolean; database: string }>("/health")
        .then((h) => {
          if (stop) return;
          setProblem(h.ok ? "" : `The database is ${h.database}. Start MongoDB, then wait a moment.`);
          if (!h.ok) timer = setTimeout(check, 3000);
          else if (wasDown) refresh(); // server just came up: find out whether this is the first run
        })
        .catch(() => {
          if (stop) return;
          wasDown = true;
          setProblem("Can't reach the CommitmentOS server yet. If start.bat is running, wait a few seconds; this page will update by itself.");
          timer = setTimeout(check, 3000);
        });
    };
    check();
    return () => { stop = true; if (timer) clearTimeout(timer); };
  }, [refresh]);
  return problem;
}

const LEDGER = [
  { from: "Email", text: "Send the Acme invoice by Friday" },
  { from: "Slack", text: "Review Rahul's payment PR today" },
  { from: "Jira", text: "COM-96 · OTP login for FinCorp" },
  { from: "Meeting", text: "Share sprint notes after stand-up" },
];

function AuthFrame({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  const problem = useServerProblem();
  return (
    <div className="grid min-h-full lg:grid-cols-[1.05fr_1fr]">
      <aside className="auth-panel relative hidden overflow-hidden p-10 text-white lg:flex lg:flex-col">
        <div className="flex items-center gap-3">
          <img src="/favicon.svg" alt="" className="size-9" />
          <div className="text-lg font-semibold">CommitmentOS</div>
        </div>
        <div className="my-auto max-w-md">
          <h2 className="text-[2.1rem] font-semibold leading-[1.15]">Every promise your team makes, in one place.</h2>
          <p className="mt-3 text-white/70">Requests from email, Slack, Jira and meetings become tasks with owners and dates, so nothing slips and no one is overbooked.</p>
          <ul className="mt-8 space-y-2.5" aria-hidden="true">
            {LEDGER.map((l, i) => (
              <li key={l.text} className="ledger-row flex items-center gap-3 rounded-xl bg-white/[0.07] px-4 py-3 ring-1 ring-white/10 backdrop-blur"
                style={{ animationDelay: `${i * 1.1}s` }}>
                <span className="ledger-box size-4 shrink-0 rounded border-2" style={{ animationDelay: `${i * 1.1 + 0.6}s` }} />
                <span className="ledger-text flex-1 truncate text-sm" style={{ animationDelay: `${i * 1.1 + 0.6}s` }}>{l.text}</span>
                <span className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-white/80">{l.from}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="text-xs text-white/50">Your data stays in your organisation. Managers see free/busy only.</div>
      </aside>
      <main className="flex items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <img src="/favicon.svg" alt="" className="size-9" />
            <div><div className="font-semibold">CommitmentOS</div><div className="text-xs text-muted">Your workplace, tracked in one place</div></div>
          </div>
          <h1 className="text-2xl font-semibold">{title}</h1>
          <p className="mt-1 text-sm text-muted">{subtitle}</p>
          {problem && <div className="mt-4"><ErrorText>{problem}</ErrorText></div>}
          <div className="page-enter mt-6">{children}</div>
        </div>
      </main>
    </div>
  );
}

function PasswordInput(props: React.InputHTMLAttributes<HTMLInputElement>) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Input {...props} type={show ? "text" : "password"} className="pr-10" />
      <button type="button" onClick={() => setShow(!show)} className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-muted hover:text-fg" aria-label={show ? "Hide password" : "Show password"}>
        {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
      </button>
    </div>
  );
}

const pwHint = "At least 8 characters, with letters and numbers.";
function pwProblem(p: string) {
  if (p.length < 8) return "Use at least 8 characters.";
  if (!/[A-Za-z]/.test(p) || !/\d/.test(p)) return "Use both letters and numbers.";
  return "";
}

export function LoginPage() {
  const { user, needsSetup, login } = useAuth();
  const nav = useNavigate();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [step2, setStep2] = useState(false);
  if (user) return <Navigate to={user.must_change_password ? "/change-password" : user.must_setup_2fa ? "/setup-2fa" : "/"} replace />;
  if (needsSetup) return <Navigate to="/setup" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      const u = await login(identifier.trim(), password);
      if ("needs_2fa" in u) { setStep2(true); setPassword(""); return; }
      nav(u.must_change_password ? "/change-password" : u.must_setup_2fa ? "/setup-2fa" : "/", { replace: true });
    } catch (err) {
      setError((err as Error).message);
    } finally { setBusy(false); }
  };
  if (step2) return (
    <AuthFrame title="Two-step sign-in" subtitle="Open your authenticator app and type the code for CommitmentOS.">
      <TwoFactorStep onBack={() => setStep2(false)} />
    </AuthFrame>
  );

  return (
    <AuthFrame title="Sign in" subtitle="Use your employee ID, work email or phone number.">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field label="Employee ID, email or phone">
          <Input autoFocus autoComplete="username" value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="EMP1024, name@company.com or 98765 43210" required />
        </Field>
        <Field label="Password">
          <PasswordInput autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <ErrorText>{error}</ErrorText>
        <Button type="submit" className="w-full" size="lg" loading={busy} disabled={!identifier || !password}>Sign in</Button>
        <p className="text-center text-xs text-muted">Forgot your password? Ask HR to reset it.</p>
      </form>
    </AuthFrame>
  );
}

export function SetupPage() {
  const { user, needsSetup, setUser } = useAuth();
  const [f, setF] = useState({ employee_id: "", name: "", email: "", phone: "", department: "Human Resources", designation: "HR Manager", password: "", confirm: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/employees" replace />;
  if (!needsSetup) return <Navigate to="/login" replace />;
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const p = pwProblem(f.password);
    if (p) return setError(p);
    if (f.password !== f.confirm) return setError("The two passwords don't match.");
    setError(""); setBusy(true);
    try {
      const { confirm: _c, ...body } = f;
      const u = await post<User>("/auth/setup", { ...body, phone: body.phone || null });
      setUser(u);
      toast.success("Your HR account is ready. Add your first employees next.");
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <AuthFrame title="Set up your organisation" subtitle="No accounts exist yet. Create the first HR account; HR then adds everyone else.">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <div className="flex gap-2 rounded-lg bg-info-soft p-3 text-sm text-info"><ShieldCheck className="mt-0.5 size-4 shrink-0" />This page is only shown once, while the database has no users.</div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Employee ID"><Input value={f.employee_id} onChange={set("employee_id")} placeholder="HR001" required /></Field>
          <Field label="Full name"><Input value={f.name} onChange={set("name")} autoComplete="name" required /></Field>
        </div>
        <Field label="Work email"><Input type="email" value={f.email} onChange={set("email")} autoComplete="email" required /></Field>
        <Field label="Phone (optional)" hint="You can sign in with this too."><Input type="tel" value={f.phone} onChange={set("phone")} autoComplete="tel" /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Department"><Input value={f.department} onChange={set("department")} /></Field>
          <Field label="Designation"><Input value={f.designation} onChange={set("designation")} /></Field>
        </div>
        <Field label="Password" hint={pwHint}><PasswordInput value={f.password} onChange={set("password")} autoComplete="new-password" /></Field>
        <Field label="Confirm password"><PasswordInput value={f.confirm} onChange={set("confirm")} autoComplete="new-password" /></Field>
        <ErrorText>{error}</ErrorText>
        <Button type="submit" className="w-full" size="lg" loading={busy}>Create HR account</Button>
      </form>
    </AuthFrame>
  );
}

export function ChangePasswordForm({ onDone, forced }: { onDone?: () => void; forced?: boolean }) {
  const { setUser } = useAuth();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const p = pwProblem(next);
    if (p) return setError(p);
    if (next !== confirm) return setError("The two new passwords don't match.");
    if (next === cur) return setError("Choose a password different from the current one.");
    setError(""); setBusy(true);
    try {
      const u = await post<User>("/auth/change-password", { current_password: cur, new_password: next });
      setUser(u);
      setCur(""); setNext(""); setConfirm("");
      toast.success("Password changed. Other devices are signed out.");
      onDone?.();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <Field label={forced ? "Temporary password from HR" : "Current password"}><PasswordInput value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" /></Field>
      <Field label="New password" hint={pwHint}><PasswordInput value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" /></Field>
      <Field label="Confirm new password"><PasswordInput value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" /></Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" loading={busy} disabled={!cur || !next || !confirm} className={forced ? "w-full" : ""}><KeyRound />Change password</Button>
    </form>
  );
}

export function ForcedTwoFactorPage() {
  const { user, logout, refresh } = useAuth();
  const nav = useNavigate();
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password" replace />;
  if (!user.must_setup_2fa) return <Navigate to="/" replace />;
  return (
    <AuthFrame title="Protect your account" subtitle={`Your role (${user.role_label}) must use two-step sign-in. It takes about a minute.`}>
      <TwoFactorSetup onDone={async () => { await refresh(); nav("/", { replace: true }); }} />
      <button onClick={logout} className="mt-4 w-full text-center text-xs text-muted hover:text-fg">Sign out instead</button>
    </AuthFrame>
  );
}

export function ForcedChangePage() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  if (!user) return <Navigate to="/login" replace />;
  if (!user.must_change_password) return <Navigate to="/" replace />;
  return (
    <AuthFrame title={`Welcome, ${user.name.split(" ")[0]}`} subtitle="HR gave you a temporary password. Choose your own before you continue.">
      <ChangePasswordForm forced onDone={() => nav(user.must_setup_2fa ? "/setup-2fa" : "/", { replace: true })} />
      <button onClick={logout} className="mt-4 w-full text-center text-xs text-muted hover:text-fg">Sign out instead</button>
    </AuthFrame>
  );
}
