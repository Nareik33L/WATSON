import { Card, ErrorNote, Loading, Notice, PageHeader } from "@/components/ui";
import { useApi } from "@/lib/useApi";

interface LiveOpportunities {
  label: string;
  hidden?: boolean;
  reason?: string;
  items: { id: string; name: string }[];
}

interface DealsPayload {
  live?: LiveOpportunities;
}

interface StatusPayload {
  live_context_visible: boolean;
  hubspot_connected: boolean;
  live_gate: { reasons: string[] };
}

export function LiveEnvironmentPage() {
  const deals = useApi<DealsPayload>("/api/deals");
  const status = useApi<StatusPayload>("/api/system-status");
  if ((deals.loading && !deals.data) || (status.loading && !status.data)) {
    return <Loading label="Checking live environment gates…" />;
  }
  if (deals.error || status.error || !deals.data || !status.data) {
    return <ErrorNote message={deals.error ?? status.error ?? "The live environment could not be checked."} onRetry={() => { deals.reload(); status.reload(); }} />;
  }
  const hidden = deals.data.live?.hidden !== false || !status.data.live_context_visible;
  return (
    <div>
      <PageHeader
        title="Live"
        description="Live HubSpot context stays hidden unless every existing security gate passes. Helios and synthetic data are not shown here."
      />
      <Notice tone="warn">
        {hidden
          ? deals.data.live?.reason ?? "Live HubSpot context is hidden because a security gate is invalid."
          : "Live HubSpot context is visible because every existing security gate passed."}
      </Notice>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Gate status</h2>
        <p className="mt-2 text-sm">HubSpot connected: {status.data.hubspot_connected ? "Yes" : "No"}.</p>
        {status.data.live_gate.reasons.length ? (
          <ul className="mt-2 list-disc pl-5 text-sm text-muted">
            {status.data.live_gate.reasons.map((reason) => <li key={reason}>{reason}</li>)}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-muted">No live-gate reasons are stored.</p>
        )}
      </Card>
      {!hidden && deals.data.live?.items.length ? (
        <Card className="mt-4">
          <h2 className="text-sm font-semibold">{deals.data.live.label}</h2>
          <ul className="mt-3 space-y-2 text-sm">
            {deals.data.live.items.map((item) => <li key={item.id}>{item.name}</li>)}
          </ul>
        </Card>
      ) : (
        <p className="mt-4 text-sm text-muted">No live opportunities are shown.</p>
      )}
    </div>
  );
}
