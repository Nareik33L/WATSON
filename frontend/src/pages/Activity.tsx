import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorNote, Loading, PageHeader, SourcePill } from "@/components/ui";
import { formatWhen } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface ActivityItem {
  id: string;
  occurred_at: string | null;
  kind: string;
  source_system: string | null;
  source_label: string;
  title: string;
  summary: string;
  href: string;
}

const KINDS = [
  { id: "all", label: "All" },
  { id: "interaction", label: "Interactions" },
  { id: "approval", label: "Approvals" },
  { id: "sync", label: "Sync" },
  { id: "audit", label: "Audit" },
];

export function ActivityPage() {
  const [kind, setKind] = useState("all");
  const api = useApi<{ items: ActivityItem[]; live?: { label: string; hidden?: boolean; reason?: string; items: { id: string; occurred_at: string; title: string; summary: string; source_reference: string; measure: string }[] } }>(`/api/activity?kind=${kind}`);
  return (
    <div>
      <PageHeader title="Activity" description="Helios demo activity stays labelled as demo. Live HubSpot activity summaries, when stored, are listed separately." />
      {api.data?.live ? (
        <div className="mb-4 rounded-xl border border-line bg-white px-4 py-3 shadow-card">
          <h2 className="text-sm font-semibold">{api.data.live.label}</h2>
          {api.data.live.hidden ? (
            <p className="mt-2 text-sm text-muted">{api.data.live.reason ?? "Live HubSpot context is hidden because a security gate is invalid."}</p>
          ) : api.data.live.items.length === 0 ? (
            <p className="mt-2 text-sm text-muted">No live HubSpot activity is stored. Missing coverage is incomplete, not proof that no activity occurred.</p>
          ) : (
            <ol className="mt-3 space-y-2">
              {api.data.live.items.map((item) => (
                <li key={item.id} className="text-sm">
                  <div className="font-medium">{item.title}</div>
                  <div className="text-xs text-muted">{item.measure} · {item.source_reference} · {formatWhen(item.occurred_at)}</div>
                </li>
              ))}
            </ol>
          )}
        </div>
      ) : null}
      <div className="mb-4 flex flex-wrap gap-2">
        {KINDS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setKind(item.id)}
            className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${kind === item.id ? "bg-navy-800 text-white ring-navy-800" : "bg-white ring-line"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      <h2 className="mb-2 text-sm font-semibold">Helios demo fixture</h2>
      {api.loading && !api.data ? <Loading label="Loading activity…" /> : null}
      {api.error ? <ErrorNote message={api.error} onRetry={api.reload} /> : null}
      <ol className="space-y-3">
        {api.data?.items.map((item) => (
          <li key={item.id} className="rounded-xl border border-line bg-white px-4 py-3 shadow-card">
            <div className="flex flex-wrap items-center gap-2">
              {item.source_system ? <SourcePill system={item.source_system} label={item.source_label} /> : <span className="text-xs text-muted">{item.source_label}</span>}
              <span className="text-xs text-muted">{formatWhen(item.occurred_at)}</span>
            </div>
            <Link to={item.href} className="mt-1 block text-sm font-medium hover:text-accent">{item.title}</Link>
            <p className="text-sm text-muted">{item.summary}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}
