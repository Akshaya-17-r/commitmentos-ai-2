import { useQuery } from "@tanstack/react-query";
import { get } from "@/lib/api";
import type { Leave } from "@/lib/types";
import { PageHeader } from "@/components/ui";
import { Approvals as LeaveApprovals } from "./Leave";
import { ApprovalsTab as TimesheetApprovals } from "./Timesheets";

// Everything waiting for a Team Lead, Manager or HR in one place, made for a quick look on a phone.
export default function ApprovalsPage() {
  const leaves = useQuery({ queryKey: ["leaves", "approvals"], queryFn: () => get<{ items: Leave[] }>("/leaves?view=approvals"), refetchInterval: 60_000 });
  return (
    <div className="space-y-6">
      <PageHeader title="Approvals" description="Leave requests and timesheets waiting for you." />
      <section aria-labelledby="ap-leave" className="space-y-3">
        <h2 id="ap-leave" className="text-sm font-semibold text-muted">Leave</h2>
        <LeaveApprovals items={leaves.data?.items} loading={leaves.isLoading} />
      </section>
      <section aria-labelledby="ap-time" className="space-y-3">
        <h2 id="ap-time" className="text-sm font-semibold text-muted">Timesheets</h2>
        <TimesheetApprovals />
      </section>
    </div>
  );
}
