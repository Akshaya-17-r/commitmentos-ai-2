import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import * as Dropdown from "@radix-ui/react-dropdown-menu";
import { BarChart3, Bell, Clock, FolderKanban, Gauge, Plug, Sparkles, CalendarCheck, CalendarClock, CalendarDays, ClipboardList, KanbanSquare, FileSpreadsheet, History, LayoutDashboard, Mail, PartyPopper, TreePalm, LogOut, Inbox, Menu, Moon, MoreHorizontal, Download, Sun, UserCog, UserRound, Users, X, type LucideIcon } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { LANGS, useLang, type Lang } from "@/lib/i18n";
import type { Role } from "@/lib/types";
import { cn, fmtDateTime } from "@/lib/utils";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { get, post } from "@/lib/api";
import type { Notification } from "@/lib/types";
import { Avatar, RoleBadge } from "./ui";

type NavItem = { to: string; label: string; icon: LucideIcon; end?: boolean };

// Each role sees only the pages it can use.
const NAV: Record<Role, NavItem[]> = {
  employee: [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/assistant", label: "Assistant", icon: Sparkles },
    { to: "/projects", label: "Projects", icon: FolderKanban },
    { to: "/planning", label: "Planning", icon: Gauge },
    { to: "/timesheets", label: "Timesheets", icon: Clock },
    { to: "/reports", label: "Reports", icon: BarChart3 },
    { to: "/calendar", label: "Calendar", icon: CalendarDays },
    { to: "/meetings", label: "Meetings", icon: CalendarClock },
    { to: "/tasks", label: "My tasks", icon: CalendarCheck },
    { to: "/email", label: "Email", icon: Mail },
    { to: "/leave", label: "Leave", icon: TreePalm },
    { to: "/holidays", label: "Holidays", icon: PartyPopper },
    { to: "/team", label: "My team", icon: Users },
    { to: "/profile", label: "My profile", icon: UserRound },
  ],
  team_lead: [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/assistant", label: "Assistant", icon: Sparkles },
    { to: "/projects", label: "Projects", icon: FolderKanban },
    { to: "/planning", label: "Planning", icon: Gauge },
    { to: "/timesheets", label: "Timesheets", icon: Clock },
    { to: "/approvals", label: "Approvals", icon: Inbox },
    { to: "/reports", label: "Reports", icon: BarChart3 },
    { to: "/delegate", label: "Delegate", icon: ClipboardList },
    { to: "/jira", label: "Jira", icon: KanbanSquare },
    { to: "/calendar", label: "Calendar", icon: CalendarDays },
    { to: "/meetings", label: "Meetings", icon: CalendarClock },
    { to: "/tasks", label: "My tasks", icon: CalendarCheck },
    { to: "/email", label: "Email", icon: Mail },
    { to: "/leave", label: "Leave", icon: TreePalm },
    { to: "/holidays", label: "Holidays", icon: PartyPopper },
    { to: "/team", label: "My team", icon: Users },
    { to: "/profile", label: "My profile", icon: UserRound },
  ],
  manager: [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/assistant", label: "Assistant", icon: Sparkles },
    { to: "/projects", label: "Projects", icon: FolderKanban },
    { to: "/planning", label: "Planning", icon: Gauge },
    { to: "/timesheets", label: "Timesheets", icon: Clock },
    { to: "/approvals", label: "Approvals", icon: Inbox },
    { to: "/reports", label: "Reports", icon: BarChart3 },
    { to: "/delegate", label: "Delegate", icon: ClipboardList },
    { to: "/jira", label: "Jira", icon: KanbanSquare },
    { to: "/calendar", label: "Calendar", icon: CalendarDays },
    { to: "/meetings", label: "Meetings", icon: CalendarClock },
    { to: "/tasks", label: "My tasks", icon: CalendarCheck },
    { to: "/email", label: "Email", icon: Mail },
    { to: "/leave", label: "Leave", icon: TreePalm },
    { to: "/holidays", label: "Holidays", icon: PartyPopper },
    { to: "/team", label: "My teams", icon: Users },
    { to: "/profile", label: "My profile", icon: UserRound },
  ],
  hr: [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/assistant", label: "Assistant", icon: Sparkles },
    { to: "/projects", label: "Projects", icon: FolderKanban },
    { to: "/planning", label: "Planning", icon: Gauge },
    { to: "/timesheets", label: "Timesheets", icon: Clock },
    { to: "/approvals", label: "Approvals", icon: Inbox },
    { to: "/reports", label: "Reports", icon: BarChart3 },
    { to: "/delegate", label: "Delegate", icon: ClipboardList },
    { to: "/jira", label: "Jira", icon: KanbanSquare },
    { to: "/calendar", label: "Calendar", icon: CalendarDays },
    { to: "/meetings", label: "Meetings", icon: CalendarClock },
    { to: "/tasks", label: "My tasks", icon: CalendarCheck },
    { to: "/email", label: "Email", icon: Mail },
    { to: "/leave", label: "Leave", icon: TreePalm },
    { to: "/holidays", label: "Holidays", icon: PartyPopper },
    { to: "/employees", label: "Employees", icon: UserCog },
    { to: "/import", label: "Import from Excel", icon: FileSpreadsheet },
    { to: "/integrations", label: "Integrations", icon: Plug },
    { to: "/activity", label: "Sign-in activity", icon: History },
    { to: "/profile", label: "My profile", icon: UserRound },
  ],
};

// Phone tab bar: the four things people do most on a phone, then "More" for the full menu.
const TABS: NavItem[] = [
  { to: "/", label: "Home", icon: LayoutDashboard, end: true },
  { to: "/tasks", label: "Tasks", icon: CalendarCheck },
  { to: "/timesheets", label: "Time", icon: Clock },
  { to: "/calendar", label: "Calendar", icon: CalendarDays },
];
// Approvers get Approvals in place of Calendar (Calendar stays under More).
const APPROVER_TABS: NavItem[] = [TABS[0], TABS[1], TABS[2], { to: "/approvals", label: "Approvals", icon: Inbox }];

function useApprovalCount(enabled: boolean) {
  const l = useQuery({ queryKey: ["leaves", "approvals"], queryFn: () => get<{ items: unknown[] }>("/leaves?view=approvals"), enabled, refetchInterval: 60_000 });
  const t = useQuery({ queryKey: ["ts-approvals"], queryFn: () => get<{ pending: unknown[] }>("/timesheets/approvals"), enabled, refetchInterval: 60_000 });
  return (l.data?.items.length || 0) + (t.data?.pending.length || 0);
}

type InstallEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> };
function useInstall() {
  const [ev, setEv] = useState<InstallEvent | null>(null);
  useEffect(() => {
    const on = (e: Event) => { e.preventDefault(); setEv(e as InstallEvent); };
    const done = () => setEv(null);
    window.addEventListener("beforeinstallprompt", on);
    window.addEventListener("appinstalled", done);
    return () => { window.removeEventListener("beforeinstallprompt", on); window.removeEventListener("appinstalled", done); };
  }, []);
  return ev ? async () => { await ev.prompt(); await ev.userChoice; setEv(null); } : null;
}

function useOnline() {
  const [on, setOn] = useState(() => navigator.onLine);
  useEffect(() => {
    const up = () => setOn(true), down = () => setOn(false);
    window.addEventListener("online", up); window.addEventListener("offline", down);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); };
  }, []);
  return on;
}

function useTheme() {
  const [dark, setDark] = useState(() => localStorage.getItem("cos.theme") === "dark");
  useEffect(() => { document.documentElement.classList.toggle("dark", dark); localStorage.setItem("cos.theme", dark ? "dark" : "light"); }, [dark]);
  return [dark, setDark] as const;
}

export default function AppShell() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [dark, setDark] = useTheme();
  const nav = useNavigate();
  const loc = useLocation();
  const install = useInstall();
  const { lang, setLang, tr } = useLang();
  const online = useOnline();
  const approver = !!user && user.role !== "employee";
  const waiting = useApprovalCount(approver);
  useEffect(() => setOpen(false), [loc.pathname]);
  if (!user) return null;
  const tabs = approver ? APPROVER_TABS : TABS;
  const inTabs = tabs.some((t) => (t.end ? loc.pathname === t.to : loc.pathname.startsWith(t.to)));

  const sidebar = (
    <aside className="flex h-full w-64 flex-col border-r bg-surface">
      <Link to="/" className="flex items-center gap-2.5 px-5 py-4">
        <img src="/favicon.svg" alt="" className="size-7" />
        <div className="leading-tight"><div className="font-semibold">CommitmentOS</div><div className="text-[11px] text-muted">AI workplace assistant</div></div>
      </Link>
      <div className="mx-3 mb-3 rounded-lg border bg-surface-2 px-3 py-2.5">
        <div className="truncate text-sm font-medium">{user.name}</div>
        <div className="mt-1 flex items-center justify-between gap-2"><span className="text-xs text-muted">{user.employee_id}</span><RoleBadge role={user.role} label={user.role_label} /></div>
      </div>
      <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-4" aria-label="Main">
        {NAV[user.role].map((it) => (
          <NavLink key={it.to} to={it.to} end={it.end}
            className={({ isActive }) => cn("flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors", isActive ? "bg-primary-soft font-medium text-primary" : "text-fg/80 hover:bg-surface-2")}>
            <it.icon className="size-4" />{tr(it.label)}
          </NavLink>
        ))}
      </nav>
      <div className="border-t px-5 py-3 text-[11px] text-muted">Phase 19 · Extras</div>
    </aside>
  );

  return (
    <div className="flex h-full">
      <div className="hidden lg:block">{sidebar}</div>
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
          <div className="relative h-full w-[min(18rem,85vw)] pt-[env(safe-area-inset-top)] [&>aside]:w-full">{sidebar}</div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b bg-surface/90 px-3 pt-[env(safe-area-inset-top)] backdrop-blur box-content sm:px-4">
          <button className="rounded-md p-1.5 hover:bg-surface-2 lg:hidden" onClick={() => setOpen(!open)} aria-label="Toggle menu">
            {open ? <X className="size-5" /> : <Menu className="size-5" />}
          </button>
          <Link to="/" className="flex items-center gap-2 lg:hidden" aria-label="CommitmentOS home"><img src="/favicon.svg" alt="" className="size-6" /><span className="font-semibold sm:hidden">CommitmentOS</span></Link>
          <div className="hidden truncate text-sm text-muted sm:block">{user.designation}{user.department ? ` · ${user.department}` : ""}</div>
          <div className="ml-auto flex items-center gap-1">
            <Bell_ />
            <button onClick={() => setDark(!dark)} className="rounded-md p-2 hover:bg-surface-2" aria-label="Toggle dark mode">{dark ? <Sun className="size-4" /> : <Moon className="size-4" />}</button>
            <Dropdown.Root>
              <Dropdown.Trigger className="ml-1 rounded-full" aria-label="Account menu"><Avatar name={user.name} className="bg-primary text-primary-fg" /></Dropdown.Trigger>
              <Dropdown.Portal>
                <Dropdown.Content align="end" sideOffset={6} className="z-50 min-w-56 rounded-lg border bg-surface p-1 shadow-lg">
                  <div className="px-2 py-1.5"><div className="text-sm font-medium">{user.name}</div><div className="text-xs text-muted">{user.email}</div></div>
                  <Dropdown.Separator className="my-1 h-px bg-border" />
                  <Dropdown.Item onSelect={() => nav("/profile")} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-surface-2"><UserRound className="size-4" />{tr("My profile")}</Dropdown.Item>
                  {install && <Dropdown.Item onSelect={install} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-surface-2"><Download className="size-4" />{tr("Install app")}</Dropdown.Item>}
                  <div className="px-2 pb-1 pt-1.5 text-xs text-muted">{tr("Language")}</div>
                  <div className="flex gap-1 px-2 pb-1.5" role="group" aria-label="Language">{LANGS.map(([k, name]) => (
                    <button key={k} lang={k} onClick={() => setLang(k as Lang)} aria-pressed={lang === k} className={cn("rounded-md border px-2 py-1 text-xs", lang === k ? "border-primary bg-primary-soft font-medium text-primary" : "hover:bg-surface-2")}>{name}</button>))}</div>
                  <Dropdown.Separator className="my-1 h-px bg-border" />
                  <Dropdown.Item onSelect={async () => { await logout(); nav("/login"); }} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm text-danger outline-none data-[highlighted]:bg-surface-2"><LogOut className="size-4" />{tr("Sign out")}</Dropdown.Item>
                </Dropdown.Content>
              </Dropdown.Portal>
            </Dropdown.Root>
          </div>
        </header>
        {!online && <div role="status" className="border-b bg-warning-soft px-4 py-2 text-center text-sm">You're offline. Changes won't save until you're connected again.</div>}
        <main className="flex-1 overflow-y-auto"><div className="mx-auto max-w-7xl px-3 py-4 pb-24 sm:px-6 sm:py-6 lg:px-8 lg:pb-6"><div key={loc.pathname} className="page-enter"><Outlet /></div></div></main>
        <nav aria-label="Quick" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t bg-surface/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden">
          {tabs.map((it) => (
            <NavLink key={it.to} to={it.to} end={it.end} aria-label={it.to === "/approvals" && waiting ? `Approvals, ${waiting} waiting` : undefined}
              className={({ isActive }) => cn("relative flex min-h-14 flex-col items-center justify-center gap-0.5 text-[11px]", isActive ? "font-medium text-primary" : "text-muted")}>
              <it.icon className="size-5" />{tr(it.label)}
              {it.to === "/approvals" && waiting > 0 && <span className="absolute left-1/2 top-1.5 ml-1.5 min-w-4 rounded-full bg-danger px-1 text-center text-[10px] font-semibold leading-4 text-white">{waiting > 9 ? "9+" : waiting}</span>}
            </NavLink>
          ))}
          <button onClick={() => setOpen(true)} aria-label="More pages" aria-expanded={open}
            className={cn("flex min-h-14 flex-col items-center justify-center gap-0.5 text-[11px]", !inTabs ? "font-medium text-primary" : "text-muted")}>
            <MoreHorizontal className="size-5" />{tr("More")}
          </button>
        </nav>
      </div>
    </div>
  );
}

function Bell_() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["notifications"], queryFn: () => get<{ unread: number; items: Notification[] }>("/notifications"), refetchInterval: 60_000 });
  const read = useMutation({ mutationFn: (ids: string[]) => post("/notifications/read", { ids }), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const unread = q.data?.unread || 0;
  return (
    <Dropdown.Root onOpenChange={(o) => o && qc.invalidateQueries({ queryKey: ["notifications"] })}>
      <Dropdown.Trigger className="relative rounded-md p-2 hover:bg-surface-2" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}>
        <Bell className="size-4" />
        {unread > 0 && <span className="absolute right-1 top-1 flex min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold leading-4 text-white">{unread > 9 ? "9+" : unread}</span>}
      </Dropdown.Trigger>
      <Dropdown.Portal>
        <Dropdown.Content align="end" sideOffset={6} className="z-50 w-[min(20rem,calc(100vw-1rem))] rounded-lg border bg-surface shadow-lg">
          <div className="flex items-center justify-between border-b px-3 py-2"><span className="text-sm font-semibold">Notifications</span>
            {unread > 0 && <button className="text-xs text-primary hover:underline" onClick={() => read.mutate([])}>Mark all read</button>}</div>
          <div className="max-h-[70vh] overflow-y-auto">
            {!q.data?.items.length ? <div className="px-3 py-6 text-center text-sm text-muted">Nothing yet</div> : q.data.items.map((n) => (
              <Dropdown.Item key={n.id} onSelect={() => { if (!n.read) read.mutate([n.id]); if (n.link) nav(n.link); }}
                className={cn("flex cursor-pointer gap-2 border-b px-3 py-2.5 text-sm outline-none last:border-0 data-[highlighted]:bg-surface-2", !n.read && "bg-primary-soft/40")}>
                <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-primary")} />
                <div className="min-w-0"><div className={cn(!n.read && "font-medium")}>{n.title}</div>{n.body && <div className="truncate text-xs text-muted">{n.body}</div>}<div className="text-[11px] text-muted">{fmtDateTime(n.created_at)}</div></div>
              </Dropdown.Item>
            ))}
          </div>
        </Dropdown.Content>
      </Dropdown.Portal>
    </Dropdown.Root>
  );
}
