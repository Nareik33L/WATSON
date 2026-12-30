import { Link } from "react-router-dom";
import { FindingList } from "@/components/synthetic/FindingList";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading, Pill } from "@/components/ui";
import { money, type SyntheticFinding, type SyntheticRecommendation, type SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface TodayPayload extends SyntheticShell {
  attention: { id: string; label: string; detail: string }[];
  findings: SyntheticFinding[];
  recommendations: SyntheticRecommendation[];
  changes: { id: string; source_label: string; opportunity_ref: string; opportunity_name?: string; field_name: string; previous_value: string; current_value: string }[];
  totals: {
    open_count: number;
    hubspot_open: number;
    excel_open: number;
    pipeline: number;
    discrepancies: number;
    suggested_matches: number;
    unmatched: number;
  };
}

export function SyntheticTodayPage() {
  const api = useApi<TodayPayload>("/api/synthetic/today");
  if (api.loading && !api.data) return <Loading label="Loading the synthetic portfolio…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The synthetic today view could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <SyntheticPage
      title="Today"
      description="What needs attention in the fictional portfolio, and the review actions already stored against HubSpot and Excel differences."
      shell={data}
      onReload={api.reload}
    >
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric label="Open opportunities" value={String(data.totals.open_count)} hint={`${data.totals.hubspot_open} HubSpot · ${data.totals.excel_open} Excel`} href="/synthetic/opportunities" />
        <Metric label="Open pipeline" value={money(data.totals.pipeline)} hint="HubSpot value when present, otherwise Excel" href="/synthetic/opportunities" />
        <Metric label="Open discrepancies" value={String(data.totals.discrepancies)} hint="Neither source is marked correct" href="/synthetic/insights" />
        <Metric label="Needs a match decision" value={String(data.totals.suggested_matches + data.totals.unmatched)} hint={`${data.totals.suggested_matches} suggested · ${data.totals.unmatched} unmatched`} href="/synthetic/opportunities?match_state=suggested" />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Needs attention</h2>
          <p className="mt-1 text-xs text-muted">Warnings, risks, and overdue actions from the deterministic monitor. Unchanged findings stay listed without being treated as new.</p>
          <FindingList
            findings={(data.findings || []).filter((item) => item.category !== "info")}
            empty="No warning, risk, or overdue monitoring findings are stored for this synthetic date."
          />
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Recommended review</h2>
          {data.recommendations.length ? (
            <ul className="mt-3 space-y-3 text-sm">
              {data.recommendations.map((item) => (
                <li key={item.id}>
                  <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="font-medium text-accent hover:underline">
                    {item.opportunity_name || item.opportunity_ref}
                  </Link>
                  <p className="mt-1">{item.review_next || item.text}</p>
                  {item.facts ? <p className="mt-1 text-xs text-muted">Facts: {item.facts}</p> : null}
                  {item.possible_explanations ? <p className="mt-1 text-xs text-muted">{item.possible_explanations.startsWith("Possible explanations") ? item.possible_explanations : `Possible explanations: ${item.possible_explanations}`}</p> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No synthetic review recommendations are stored.</p>
          )}
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Recent source-record changes</h2>
        <p className="mt-1 text-xs text-muted">These are HubSpot or Excel record updates. They are not customer engagement.</p>
        {data.changes.length ? (
          <ul className="mt-3 space-y-2 text-sm">
            {data.changes.map((item) => (
              <li key={item.id}>
                <Pill tone="info">{item.source_label}</Pill>{" "}
                <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="text-accent hover:underline">{item.opportunity_name || item.opportunity_ref}</Link>
                {" "}{item.field_name}: {item.previous_value || "blank"} → {item.current_value || "blank"}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No source-record changes are stored for this synthetic date.</p>
        )}
      </Card>
    </SyntheticPage>
  );
}

function Metric({ label, value, hint, href }: { label: string; value: string; hint: string; href: string }) {
  return (
    <Link to={href} className="rounded-xl border border-line bg-white p-4 shadow-card hover:border-slate-300">
      <div className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      <div className="mt-1 text-xs text-muted">{hint}</div>
    </Link>
  );
}
