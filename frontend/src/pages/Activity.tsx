import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ErrorNote, Loading, PageHeader, SourcePill } from "@/components/ui";
import { getJson } from "@/lib/api";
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

interface LiveActivityItem {
  id: string;
  occurred_at: string;
  title: string;
  summary: string;
  source_reference: string;
  measure: string;
}

interface LiveActivity {
  label: string;
  hidden?: boolean;
  reason?: string;
  items: LiveActivityItem[];
  count: number;
  limit: number;
  offset: number;
  next_offset: number | null;
  page_complete: boolean;
  truncated: boolean;
  retrieval?: { status: string; complete: boolean; reason: string };
}

interface ActivityPayload {
  items: ActivityItem[];
  live?: LiveActivity;
}

const KINDS = [
  { id: "all", label: "All" },
  { id: "interaction", label: "Interactions" },
  { id: "approval", label: "Approvals" },
  { id: "sync", label: "Sync" },
  { id: "audit", label: "Audit" },
];

const LIVE_PAGE_SIZE = 100;

export function ActivityPage() {
  const [kind, setKind] = useState("all");
  const api = useApi<ActivityPayload>(`/api/activity?kind=${kind}&live_limit=${LIVE_PAGE_SIZE}&live_offset=0`);
  const [liveItems, setLiveItems] = useState<LiveActivityItem[]>([]);
  const [liveMeta, setLiveMeta] = useState<LiveActivity | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    setLiveItems(api.data?.live?.items ?? []);
    setLiveMeta(api.data?.live ?? null);
    setLiveError(null);
  }, [api.data]);

  async function loadMoreLive() {
    if (liveMeta?.next_offset == null) return;
    setLoadingMore(true);
    try {
      const next = await getJson<ActivityPayload>(
        `/api/activity?kind=${kind}&live_limit=${LIVE_PAGE_SIZE}&live_offset=${liveMeta.next_offset}`,
      );
      setLiveItems((current) => [...current, ...(next.live?.items ?? [])]);
      setLiveMeta(next.live ?? liveMeta);
      setLiveError(null);
    } catch (reason: unknown) {
      setLiveError(reason instanceof Error ? reason.message : "The next live activity page could not be loaded.");
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <div>
      <PageHeader title="Activity" description="Helios demo activity stays labelled as demo. Live HubSpot activity summaries, when stored, are listed separately." />
      {liveMeta ? (
        <div className="mb-4 rounded-xl border border-line bg-white px-4 py-3 shadow-card">
          <h2 className="text-sm font-semibold">{liveMeta.label}</h2>
          {liveMeta.retrieval && !liveMeta.retrieval.complete ? (
            <p className="mt-2 text-sm text-muted">{liveMeta.retrieval.reason}</p>
          ) : null}
          {liveMeta.hidden ? (
            <>
              {liveMeta.reason && liveMeta.reason !== liveMeta.retrieval?.reason ? (
                <p className="mt-2 text-sm text-muted">{liveMeta.reason}</p>
              ) : null}
              <p className="mt-2 text-sm text-muted">Live HubSpot context is hidden. Missing or unavailable retrieval is incomplete, not proof that no activity occurred.</p>
            </>
          ) : liveItems.length === 0 ? (
            <p className="mt-2 text-sm text-muted">No live HubSpot activity is stored. Missing coverage is incomplete, not proof that no activity occurred.</p>
          ) : (
            <>
              <p className="mt-2 text-xs text-muted">
                Showing {liveItems.length} of {liveMeta.count} stored live activities. Pages are bounded. This list is not silently truncated.
              </p>
              <ol className="mt-3 space-y-2">
                {liveItems.map((item) => (
                  <li key={item.id} className="text-sm">
                    <div className="font-medium">{item.title}</div>
                    <div className="text-xs text-muted">{item.measure} · {item.source_reference} · {formatWhen(item.occurred_at)}</div>
                  </li>
                ))}
              </ol>
              {liveMeta.next_offset != null ? (
                <button
                  type="button"
                  onClick={() => void loadMoreLive()}
                  disabled={loadingMore}
                  className="mt-3 rounded-full bg-navy-800 px-3 py-1 text-xs font-medium text-white"
                >
                  {loadingMore ? "Loading more live activity…" : "Load more live activity"}
                </button>
              ) : null}
              {liveError ? <p className="mt-2 text-sm text-muted">{liveError}</p> : null}
            </>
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
