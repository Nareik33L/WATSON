import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading } from "@/components/ui";
import type { SyntheticChange, SyntheticDiscrepancy, SyntheticRecommendation, SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface InsightsPayload extends SyntheticShell {
  discrepancies: SyntheticDiscrepancy[];
  risks: { id: string; label: string; detail: string }[];
  changes: SyntheticChange[];
  recommendations: SyntheticRecommendation[];
  note: string;
}

export function SyntheticInsightsPage() {
  const api = useApi<InsightsPayload>("/api/synthetic/insights");
  if (api.loading && !api.data) return <Loading label="Loading synthetic insights…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic insights could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <SyntheticPage
      title="Insights"
      description="Discrepancies, risks, source changes, and review recommendations from the fictional portfolio. Facts stay separate from possible explanations."
      shell={data}
      onReload={api.reload}
    >
      <p className="mt-3 text-sm text-muted">{data.note}</p>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Risks on this synthetic date</h2>
          {data.risks.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.risks.map((item) => (
                <li key={item.id}><div className="font-medium">{item.label}</div><div className="text-muted">{item.detail}</div></li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No stale, overdue, or missing-next-action risks are stored for this date.</p>
          )}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Recommended review</h2>
          {data.recommendations.length ? (
            <ul className="mt-3 space-y-3 text-sm">
              {data.recommendations.map((item) => (
                <li key={item.id}>
                  <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="font-medium text-accent hover:underline">{item.opportunity_name || item.opportunity_ref}</Link>
                  <p className="mt-1">{item.review_next || item.text}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No review recommendations are stored.</p>
          )}
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">HubSpot and Excel discrepancies</h2>
        {data.discrepancies.length ? (
          <ul className="mt-3 space-y-4">
            {data.discrepancies.map((item) => (
              <li key={item.id} className="rounded-lg border border-line p-3 text-sm">
                <Link to={`/synthetic/opportunities/${item.hubspot_ref || item.excel_ref}`} className="font-medium text-accent hover:underline">
                  {item.hubspot_ref || item.excel_ref}
                </Link>
                <p className="mt-1">What differs: {item.what_differs}. HubSpot: {item.hubspot_value || "blank"}. Excel: {item.excel_value || "blank"}.</p>
                <p className="mt-1">Facts: {item.facts}</p>
                <p className="mt-1">Possible explanations: {item.possible_explanations}</p>
                <p className="mt-1">Why it matters: {item.why_it_matters}</p>
                <p className="mt-1">Review next: {item.review_action}</p>
                <p className="mt-1 text-xs text-muted">Evidence: {item.supporting_evidence}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No open discrepancies are stored.</p>
        )}
      </Card>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Source changes</h2>
        {data.changes.length ? (
          <ul className="mt-3 space-y-2 text-sm">
            {data.changes.map((item) => (
              <li key={item.id}>{item.source_label} {item.opportunity_name || item.opportunity_ref} {item.field_name}: {item.previous_value || "blank"} → {item.current_value || "blank"}</li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No source changes are stored yet. Advance the timeline to release later workbook versions and HubSpot updates.</p>
        )}
      </Card>
    </SyntheticPage>
  );
}
