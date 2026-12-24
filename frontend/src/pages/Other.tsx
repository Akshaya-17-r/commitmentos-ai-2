import { SecurityCards } from "@/components/Security";
import ChatSettings from "@/components/ChatSettings";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Mail, Phone, Search, Users } from "lucide-react";
import { get } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AuditEntry, User } from "@/lib/types";
import { fmtDate, fmtDateTime } from "@/lib/utils";
import { Avatar, Card, CardBody, CardHeader, Empty, Input, PageHeader, RoleBadge, Spinner } from "@/components/ui";
import { ActivityList } from "./Dashboard";
import { ChangePasswordForm } from "./Auth";

const TEAM_TEXT: Record<string, string> = {
  employee: "Your Team Lead, your manager and your teammates.",
  team_lead: "Your manager and everyone in your team.",
  manager: "Your Team Leads and everyone in their teams.",
};

export function TeamPage() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 250); return () => clearTimeout(t); }, [q]);
  const list = useQuery({ queryKey: ["people", debounced], queryFn: () => get<{ items: User[] }>(`/people${debounced ? `?q=${encodeURIComponent(debounced)}` : ""}`) });
  const people = (list.data?.items || []).filter((u) => u.id !== user?.id);
  return (
    <div>
      <PageHeader title={user?.role === "manager" ? "My teams" : "My team"} description={TEAM_TEXT[user?.role || "employee"]} />
      <div className="relative mb-4 max-w-md">
        <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, ID or department" className="pl-9" aria-label="Search people" />
      </div>
      {list.isLoading ? <Spinner /> : !people.length ? <Card><Empty icon={Users} title={debounced ? "No one matches" : "No one here yet"} text={debounced ? undefined : "HR adds people to teams."} /></Card> : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {people.map((u) => (
            <Card key={u.id} className="p-4">
              <div className="flex items-start gap-3">
                <Avatar name={u.name} className="size-10" />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{u.name}</div>
                  <div className="truncate text-xs text-muted">{u.employee_id} · {u.designation}</div>
                  <div className="mt-2"><RoleBadge role={u.role} label={u.role_label} /></div>
                </div>
              </div>
              <div className="mt-3 space-y-1 border-t pt-3 text-sm">
                <a href={`mailto:${u.email}`} className="flex items-center gap-2 truncate text-primary hover:underline"><Mail className="size-3.5 shrink-0" />{u.email}</a>
                {u.phone && <a href={`tel:${u.phone}`} className="flex items-center gap-2 text-primary hover:underline"><Phone className="size-3.5 shrink-0" />{u.phone}</a>}
                <div className="text-xs text-muted">{u.department}{u.team_lead_name ? ` · Team of ${u.team_lead_name}` : ""}</div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

export function ActivityPage() {
  const q = useQuery({ queryKey: ["audit"], queryFn: () => get<{ items: AuditEntry[] }>("/audit?limit=200") });
  return (
    <div>
      <PageHeader title="Sign-in activity" description="The last 200 sign-ins and account changes. Entries can't be edited or removed." />
      <Card>{q.isLoading ? <Spinner /> : <ActivityList items={q.data?.items || []} />}</Card>
    </div>
  );
}

export function ProfilePage() {
  const { user } = useAuth();
  if (!user) return null;
  const rows: [string, React.ReactNode][] = [
    ["Employee ID", user.employee_id], ["Email", user.email], ["Phone", user.phone || "—"],
    ["Role", <RoleBadge key="r" role={user.role} label={user.role_label} />], ["Department", user.department || "—"], ["Designation", user.designation || "—"],
    ["Team Lead", user.team_lead_name || "—"], ["Manager", user.manager_name || "—"], ["Joined", fmtDate(user.joined_on)], ["Last sign-in", fmtDateTime(user.last_login_at)],
  ];
  return (
    <div>
      <PageHeader title="My profile" description="Only HR can change these details. Ask HR if something is wrong." />
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader title={user.name} description={user.designation || undefined} />
          <dl className="divide-y">
            {rows.map(([k, v]) => <div key={k} className="grid grid-cols-3 gap-4 px-5 py-3 text-sm"><dt className="text-muted">{k}</dt><dd className="col-span-2">{v}</dd></div>)}
          </dl>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Change password" description="You'll stay signed in here; other devices are signed out." />
          <CardBody><ChangePasswordForm /></CardBody>
        </Card>
        <ChatSettings />
        <SecurityCards />
      </div>
    </div>
  );
}
