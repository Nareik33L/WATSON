import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { FindingList } from "@/components/synthetic/FindingList";
import { FactBlock, SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Button, Card, ErrorNote, Input, Loading, Notice, Pill } from "@/components/ui";
import { sendJson } from "@/lib/api";
import { formatDate, formatWhen } from "@/lib/format";
import {
  matchTone,
  money,
  type SyntheticActivity,
  type SyntheticChange,
  type SyntheticDiscrepancy,
  type SyntheticFinding,
  type SyntheticOpportunity,
  type SyntheticRecommendation,
  type SyntheticShell,
  type SyntheticTodayAction,
} from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface DetailPayload extends SyntheticShell {
  opportunity: SyntheticOpportunity;
  hubspot: Record<string, string> | null;
  excel: Record<string, string | string[]> | null;
  match: { state: string; rule_id: string; confidence: string; evidence: string; hubspot_ref: string; excel_ref: string };
  discrepancies: SyntheticDiscrepancy[];
  history: { id: string; source_system: string; stage: string; value: string; close_date: string; recorded_at: string }[];
  changes: SyntheticChange[];
  activity: SyntheticActivity[];
  recommendations: SyntheticRecommendation[];
  findings: SyntheticFinding[];
  recommended_actions: SyntheticTodayAction[];
  review_note: string;
}

export function SyntheticOpportunityDetailPage() {
  const { id } = useParams();
  const api = useApi<DetailPayload>(id ? `/api/synthetic/opportunities/${encodeURIComponent(decodeURIComponent(id))}` : null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState("");
  const [draft, setDraft] = useState("");
  if (api.loading && !api.data) return <Loading label="Loading the synthetic opportunity…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "That synthetic opportunity is not in the loaded portfolio."} onRetry={api.reload} />;
  const data = api.data;
  const opportunity = data.opportunity;

  async function decide(path: string) {
    setBusy(path);
    setError("");
    try {
      await sendJson(path, "POST", { excel_ref: data.match.excel_ref, hubspot_ref: data.match.hubspot_ref });
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The match decision was not stored.");
    } finally {
      setBusy("");
    }
  }

  async function decideAction(item: SyntheticTodayAction, decision: string, editedText = "") {
    if (!item.recommendation_id) return;
    setBusy(item.recommendation_id);
    setError("");
    try {
      await sendJson(`/api/synthetic/today/actions/${item.recommendation_id}/decision`, "POST", {
        decision,
        edited_text: editedText,
        defer_days: 7,
      });
      setEditing("");
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The decision could not be saved.");
    } finally {
      setBusy("");
    }
  }

  return (
    <SyntheticPage
      title={opportunity.name}
      description={`${opportunity.company_name}. Facts from each source stay separate from suggestions and possible explanations.`}
      shell={data}
      onReload={api.reload}
    >
      <Link to="/synthetic/opportunities" className="mt-3 inline-block text-sm text-accent hover:underline">Back to synthetic opportunities</Link>
      <div className="mt-3 flex flex-wrap gap-2">
        <Pill tone={matchTone(data.match.state)}>{data.match.state}</Pill>
        <Pill>{opportunity.source_label}</Pill>
      </div>
      <p className="mt-2 text-sm text-muted">{data.match.confidence}</p>
      <Notice tone="warn">{data.review_note}</Notice>
      {data.match.state === "suggested" ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" disabled={Boolean(busy)} onClick={() => void decide("/api/synthetic/matches/confirm")}>Confirm suggested match</Button>
          <Button disabled={Boolean(busy)} onClick={() => void decide("/api/synthetic/matches/reject")}>Reject suggested match</Button>
        </div>
      ) : null}
      {error ? <div className="mt-3"><ErrorNote message={error} /></div> : null}
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Synthetic HubSpot</h2>
          {data.hubspot ? (
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <FactBlock label="Deal id" value={String(data.hubspot.id)} />
              <FactBlock label="Stage" value={String(data.hubspot.stage)} />
              <FactBlock label="Value" value={money(String(data.hubspot.value))} />
              <FactBlock label="Owner" value={String(data.hubspot.owner)} />
              <FactBlock label="Close date" value={formatDate(String(data.hubspot.close_date))} />
              <FactBlock label="Next action" value={String(data.hubspot.outstanding_action_status)} />
              <FactBlock label="Last customer engagement" value={formatWhen(String(data.hubspot.last_customer_engagement_at))} />
              <FactBlock label="Last internal activity" value={formatWhen(String(data.hubspot.last_internal_activity_at))} />
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted">No synthetic HubSpot deal is stored for this opportunity.</p>
          )}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Synthetic Excel</h2>
          {data.excel ? (
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <FactBlock label="Excel id" value={String(data.excel.id)} />
              <FactBlock label="HubSpot deal id on the row" value={String(data.excel.hubspot_deal_id || "blank")} />
              <FactBlock label="Stage" value={String(data.excel.stage)} />
              <FactBlock label="Value" value={money(String(data.excel.value))} />
              <FactBlock label="Owner" value={String(data.excel.owner)} />
              <FactBlock label="Close date" value={formatDate(String(data.excel.close_date))} />
              <FactBlock label="Next step" value={String(data.excel.next_step)} />
              <FactBlock label="Workbook version" value={String(data.excel.workbook_version)} />
              <FactBlock label="Validation" value={String(data.excel.validation_status)} />
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted">No synthetic Excel row is stored for this opportunity.</p>
          )}
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Recommended actions</h2>
        <p className="mt-1 text-sm text-muted">Today shows the short prioritised list. Further actions for this opportunity stay here.</p>
        {(data.recommended_actions || []).length ? (
          <ul className="mt-3 space-y-4">
            {(data.recommended_actions || []).map((item) => (
              <li key={item.recommendation_id || item.id} className="rounded-lg border border-line p-3 text-sm">
                <div className="font-medium">{item.what_to_do}</div>
                {item.edited && item.original_text ? <p className="mt-1 text-xs text-muted">Original recommendation: {item.original_text}</p> : null}
                {item.reconsideration_note ? <p className="mt-1 text-xs text-muted">{item.reconsideration_note}</p> : null}
                <p className="mt-1">Why now: {item.why_now}</p>
                {item.facts ? <p className="mt-1">Facts: {item.facts}</p> : null}
                <p className="mt-1">Evidence: {item.evidence}</p>
                <p className="mt-1">Next step: {item.next_step}</p>
                {item.interpretation ? <p className="mt-1">Interpretation: {item.interpretation}</p> : null}
                {editing === item.recommendation_id ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Input value={draft} onChange={(event) => setDraft(event.target.value)} aria-label="Edited recommendation" />
                    <Button variant="primary" disabled={busy === item.recommendation_id} onClick={() => void decideAction(item, "edit", draft)}>Save edit</Button>
                    <Button onClick={() => setEditing("")}>Cancel</Button>
                  </div>
                ) : (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button disabled={!item.recommendation_id || Boolean(busy)} onClick={() => void decideAction(item, "accept")}>Accept</Button>
                    <Button disabled={!item.recommendation_id || Boolean(busy)} onClick={() => void decideAction(item, "complete")}>Mark complete</Button>
                    <Button disabled={!item.recommendation_id || Boolean(busy)} onClick={() => void decideAction(item, "reject")}>Reject</Button>
                    <Button disabled={!item.recommendation_id || Boolean(busy)} onClick={() => void decideAction(item, "defer")}>Defer 7 days</Button>
                    <Button
                      disabled={!item.recommendation_id || Boolean(busy)}
                      onClick={() => {
                        setEditing(item.recommendation_id || "");
                        setDraft(item.what_to_do);
                      }}
                    >
                      Edit
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No recommended action is stored for this opportunity.</p>
        )}
      </Card>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Monitoring findings</h2>
        <FindingList
          findings={data.findings || []}
          empty="No monitoring finding is stored for this opportunity."
          showResolved
        />
      </Card>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Differences that need review</h2>
        {data.discrepancies.length ? (
          <ul className="mt-3 space-y-4">
            {data.discrepancies.map((item) => (
              <li key={item.id} className="rounded-lg border border-line p-3 text-sm">
                <div className="font-medium">What differs: {item.what_differs}</div>
                <p>HubSpot value: {item.hubspot_value || "blank"}</p>
                <p>Excel value: {item.excel_value || "blank"}</p>
                <p className="mt-2"><span className="font-medium">Facts:</span> {item.facts}</p>
                <p className="mt-1"><span className="font-medium">Possible explanations:</span> {item.possible_explanations}</p>
                <p className="mt-1"><span className="font-medium">Why it matters:</span> {item.why_it_matters}</p>
                <p className="mt-1"><span className="font-medium">Review next:</span> {item.review_action}</p>
                <p className="mt-1 text-xs text-muted">Evidence: {item.supporting_evidence}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No open discrepancy is stored for this opportunity.</p>
        )}
      </Card>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Historical changes</h2>
          {data.history.length || data.changes.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.changes.map((item) => (
                <li key={item.id}>{item.source_label} {item.field_name}: {item.previous_value || "blank"} → {item.current_value || "blank"} · {item.changed_at}</li>
              ))}
              {data.history.map((item) => (
                <li key={item.id}>{item.source_system} snapshot · {item.stage} · {money(item.value)} · {formatDate(item.close_date)} · {formatWhen(item.recorded_at)}</li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No historical change is stored yet.</p>
          )}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Related activity</h2>
          {data.activity.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.activity.map((item) => (
                <li key={item.id}>
                  <div className="font-medium">{item.summary}</div>
                  <div className="text-xs text-muted">{item.measure_label} · {formatWhen(item.occurred_at)}</div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No related synthetic activity is stored.</p>
          )}
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">What needs review and why</h2>
        {data.recommendations.length ? (
          <ul className="mt-3 space-y-3 text-sm">
            {data.recommendations.map((item) => (
              <li key={item.id}>
                <p>{item.review_next || item.text}</p>
                {item.why_it_matters ? <p className="text-muted">Why it matters: {item.why_it_matters}</p> : null}
                {item.facts ? <p className="text-muted">Facts: {item.facts}</p> : null}
                {item.possible_explanations ? <p className="text-muted">Possible explanations: {item.possible_explanations}</p> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No review recommendation is stored for this opportunity.</p>
        )}
        {data.match.evidence ? <p className="mt-3 text-xs text-muted">Match evidence: {data.match.evidence}</p> : null}
      </Card>
    </SyntheticPage>
  );
}
