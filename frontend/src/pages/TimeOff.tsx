import { NavLink, useSearchParams } from "react-router-dom";
import { PartyPopper, TreePalm } from "lucide-react";
import { cn } from "@/lib/utils";
import LeavePage from "./Leave";
import HolidaysPage from "./Holidays";

// Leave and holidays live together: one place for "when is someone away".
export default function TimeOffPage() {
  const [q] = useSearchParams();
  const tab = q.get("tab") === "holidays" ? "holidays" : "leave";
  const tabs = [
    { key: "leave", label: "Leave", icon: TreePalm, to: "/leave" },
    { key: "holidays", label: "Holidays", icon: PartyPopper, to: "/leave?tab=holidays" },
  ];
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Time off" className="inline-flex rounded-xl border bg-surface p-1 shadow-sm">
        {tabs.map((t) => (
          <NavLink key={t.key} to={t.to} role="tab" aria-selected={tab === t.key}
            className={cn("flex items-center gap-2 rounded-lg px-4 py-1.5 text-sm transition-all",
              tab === t.key ? "bg-primary text-primary-fg shadow" : "text-muted hover:text-fg")}>
            <t.icon className="size-4" />{t.label}
          </NavLink>
        ))}
      </div>
      <div key={tab} className="page-enter">{tab === "holidays" ? <HolidaysPage /> : <LeavePage />}</div>
    </div>
  );
}
