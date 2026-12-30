import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Loader2, X, type LucideIcon } from "lucide-react";
import { cn, initials } from "@/lib/utils";

/* Button */
const variants = {
  default: "bg-primary text-primary-fg hover:bg-primary/90 shadow-sm",
  outline: "border bg-surface hover:bg-surface-2",
  ghost: "hover:bg-surface-2",
  danger: "bg-danger text-white hover:bg-danger/90",
  soft: "bg-primary-soft text-primary hover:bg-primary-soft/70",
};
const sizes = { default: "h-9 px-4", sm: "h-8 px-3 text-xs", lg: "h-10 px-5", icon: "size-9" };
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof variants; size?: keyof typeof sizes; loading?: boolean;
}
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "default", loading, children, disabled, ...p }, ref) => (
    <button ref={ref} disabled={disabled || loading}
      className={cn("inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0", variants[variant], sizes[size], className)} {...p}>
      {loading && <Loader2 className="animate-spin" />}{children}
    </button>
  ),
);
Button.displayName = "Button";

/* Card */
export const Card = ({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) => (
  <div className={cn("rounded-[var(--radius-card)] border bg-surface shadow-[0_1px_2px_rgba(16,24,40,0.04)]", className)} {...p} />
);
export const CardHeader = ({ title, description, action, icon: Icon }: { title: React.ReactNode; description?: React.ReactNode; action?: React.ReactNode; icon?: LucideIcon }) => (
  <div className="flex flex-wrap items-start justify-between gap-3 border-b px-4 py-2.5 sm:px-5">
    <div className="flex min-w-[min(12rem,100%)] flex-1 items-start gap-3">
      {Icon && <div className="sec-chip mt-0.5 rounded-lg p-1.5"><Icon className="size-4" /></div>}
      <div className="min-w-0"><h3 className="font-semibold leading-tight">{title}</h3>{description && <p className="mt-0.5 text-sm text-muted">{description}</p>}</div>
    </div>
    {action}
  </div>
);
export const CardBody = ({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) => <div className={cn("p-4", className)} {...p} />;

/* Badge */
const tones = {
  neutral: "bg-surface-2 text-muted", primary: "bg-primary-soft text-primary", success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-[oklch(0.5_0.12_65)] dark:text-warning", danger: "bg-danger-soft text-danger", info: "bg-info-soft text-info",
};
export type Tone = keyof typeof tones;
export const Badge = ({ tone = "neutral", className, children }: { tone?: Tone; className?: string; children: React.ReactNode }) => (
  <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium", tones[tone], className)}>{children}</span>
);
export const RoleBadge = ({ role, label }: { role: string; label: string }) => (
  <span className={cn(`role-${role}`, "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium")}
    style={{ color: "var(--role)", borderColor: "color-mix(in oklch, var(--role) 35%, transparent)" }}>
    <span className="size-1.5 rounded-full" style={{ background: "var(--role)" }} />{label}
  </span>
);

/* Form controls */
const field = "w-full rounded-lg border bg-surface px-3 text-sm placeholder:text-muted/70 focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60";
export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...p }, ref) => <input ref={ref} className={cn(field, "h-9", className)} {...p} />,
);
Input.displayName = "Input";
export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, ...p }, ref) => <select ref={ref} className={cn(field, "h-9 pr-8", className)} {...p} />,
);
Select.displayName = "Select";
export function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactElement<{ id?: string }>; className?: string }) {
  const auto = React.useId();
  const id = children.props.id || auto;
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      {React.cloneElement(children, { id })}
      {hint && <p className="text-xs text-muted">{hint}</p>}
    </div>
  );
}
export const ErrorText = ({ children }: { children?: React.ReactNode }) =>
  children ? <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger">{children}</p> : null;

/* Dialog */
export const Dialog = DialogPrimitive.Root;
export function DialogContent({ title, description, children, className }: { title: string; description?: string; children: React.ReactNode; className?: string }) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-slate-950/40 backdrop-blur-[2px]" />
      <DialogPrimitive.Content className={cn("fixed left-1/2 top-1/2 z-50 max-h-[90vh] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border bg-surface p-6 shadow-xl", className)}>
        <div className="mb-4 pr-6">
          <DialogPrimitive.Title className="text-lg font-semibold">{title}</DialogPrimitive.Title>
          {description ? <DialogPrimitive.Description className="mt-1 text-sm text-muted">{description}</DialogPrimitive.Description> : <DialogPrimitive.Description className="sr-only">{title}</DialogPrimitive.Description>}
        </div>
        {children}
        <DialogPrimitive.Close className="absolute right-4 top-4 rounded-md p-1 text-muted hover:bg-surface-2" aria-label="Close"><X className="size-4" /></DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

/* Bits */
function useCountUp(target: number, ms = 700) {
  const [n, setN] = React.useState(0);
  React.useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) { setN(target); return; }
    let raf = 0; const t0 = performance.now();
    const step = (t: number) => { const k = Math.min(1, (t - t0) / ms); setN(Math.round(target * (1 - Math.pow(1 - k, 3)))); if (k < 1) raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return n;
}
function CountUp({ value }: { value: number }) { return <>{useCountUp(value)}</>; }

export function Stat({ label, value, icon: Icon, tone = "primary", hint }: { label: string; value: React.ReactNode; icon: LucideIcon; tone?: Tone; hint?: string }) {
  return (
    <Card className="group p-4">
      <div className="flex items-center justify-between gap-2"><span className="text-sm text-muted">{label}</span>
        <span className={cn("rounded-lg p-1.5 transition-transform group-hover:scale-110", tone === "primary" ? "sec-chip" : tones[tone])}><Icon className="size-4" /></span></div>
      <div className="stat-value mt-1.5 text-2xl font-semibold tracking-tight">{typeof value === "number" ? <CountUp value={value} /> : value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted">{hint}</div>}
    </Card>
  );
}
export const Avatar = ({ name, className }: { name?: string; className?: string }) => (
  <span className={cn("inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-soft text-xs font-semibold text-primary", className)}>{initials(name)}</span>
);
export const Empty = ({ icon: Icon, title, text }: { icon: LucideIcon; title: string; text?: string }) => (
  <div className="flex flex-col items-center px-6 py-10 text-center">
    <span className="empty-icon rounded-2xl bg-surface-2 p-3"><Icon className="size-7 text-muted/70" /></span><div className="mt-3 font-medium">{title}</div>{text && <p className="mt-1 max-w-sm text-sm text-muted">{text}</p>}
  </div>
);
export const Spinner = () => (
  <div className="space-y-3 py-2" aria-busy="true" aria-label="Loading">
    <div className="skeleton h-6 w-48" />
    <div className="grid gap-3 sm:grid-cols-3"><div className="skeleton h-20" /><div className="skeleton h-20" /><div className="skeleton h-20" /></div>
    <div className="skeleton h-32" />
  </div>
);
export const PageHeader = ({ title, description, action }: { title: string; description?: string; action?: React.ReactNode }) => (
  <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
    <div><h1 className="page-title text-[1.5rem] font-bold leading-tight tracking-tight">{title}</h1>{description && <p className="mt-1 text-sm text-muted">{description}</p>}</div>
    {action}
  </div>
);
