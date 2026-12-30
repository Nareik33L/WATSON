import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Button, Card, ErrorNote, Input, Loading, Pill } from "@/components/ui";
import { sendJson } from "@/lib/api";
import type { SyntheticShell, SyntheticTodayAction, SyntheticTodayGroup } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface TodayPayload extends SyntheticShell {
  question: string;
  control_note: string;
  ai_message?: string;
  ai_used?: boolean;
  ai_state?: string;
  remaining_note?: string;
  actions: SyntheticTodayAction[];
  groups: SyntheticTodayGroup[];
}

export function SyntheticTodayPage() {
  const api = useApi<TodayPayload>("/api/synthetic/today");
  const [editing, setEditing] = useState<string>("");
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const aiState = api.data?.ai_state;
  useEffect(() => {
    if (aiState !== "processing" && aiState !== "busy") return;
    const timer = window.setInterval(() => api.reload(), 800);
    return () => window.clearInterval(timer);
  }, [aiState]);
  const canRetry = aiState === "timeout" || aiState === "invalid" || aiState === "failed";
  if (api.loading && !api.data) return <Loading label="Loading the synthetic portfolio…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The synthetic today view could not be loaded."} onRetry={api.reload} />;
  const data = api.data;

  async function decide(item: SyntheticTodayAction, decision: string, editedText = "") {
    if (!item.recommendation_id) return;
    setBusy(item.recommendation_id);
    setDecisionError("");
    try {
      await sendJson(`/api/synthetic/today/actions/${item.recommendation_id}/decision`, "POST", {
        decision,
        edited_text: editedText,
        defer_days: 7,
      });
      setEditing("");
      api.reload();
    } catch (reason) {
      setDecisionError(reason instanceof Error ? reason.message : "The decision could not be saved.");
    } finally {
      setBusy("");
    }
  }

  return (
    <SyntheticPage
      title="Today"
      description={data.question || "What should I do today to move my opportunities forward?"}
      shell={data}
      onReload={api.reload}
    >
      <p className="mt-3 max-w-3xl text-sm text-muted">
        {data.control_note || "Sales OS recommends and organises this work. It does not contact the customer or change HubSpot or Excel."}
      </p>
      {data.ai_message ? <p className="mt-2 max-w-3xl text-sm text-muted">{data.ai_message}</p> : null}
      {canRetry ? (
        <div className="mt-2">
          <Button
            disabled={Boolean(busy)}
            onClick={() => {
              setBusy("retry");
              void sendJson("/api/synthetic/today/retry", "POST", {})
                .then(() => api.reload())
                .catch((reason) => {
                  setDecisionError(reason instanceof Error ? reason.message : "The local model retry could not be started.");
                })
                .finally(() => setBusy(""));
            }}
          >
            Retry local AI
          </Button>
        </div>
      ) : null}
      {data.remaining_note ? <p className="mt-2 max-w-3xl text-sm text-muted">{data.remaining_note}</p> : null}
      {decisionError ? <p className="mt-2 text-sm text-bad">{decisionError}</p> : null}
      {data.groups.length ? (
        <div className="mt-4 space-y-4">
          {data.groups.map((group) => (
            <Card key={group.id}>
              <h2 className="text-sm font-semibold">{group.label}</h2>
              <ol className="mt-3 space-y-4">
                {group.items.map((item, index) => (
                  <li key={item.recommendation_id || item.id} className="rounded-lg border border-line p-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <Pill tone={group.id === "overdue" ? "bad" : group.id === "do_today" ? "warn" : "info"}>{index + 1}</Pill>
                      <span className="font-medium">{item.what_to_do}</span>
                    </div>
                    {item.edited && item.original_text ? <p className="mt-1 text-xs text-muted">Original recommendation: {item.original_text}</p> : null}
                    {item.reconsideration_note ? <p className="mt-1 text-xs text-muted">{item.reconsideration_note}</p> : null}
                    <p className="mt-2">
                      <Link to={`/synthetic/opportunities/${encodeURIComponent(item.opportunity_ref)}`} className="font-medium text-accent hover:underline">
                        {item.customer_name} · {item.opportunity_name}
                      </Link>
                    </p>
                    <p className="mt-1">Why now: {item.why_now}</p>
                    {item.facts ? <p className="mt-1">Facts: {item.facts}</p> : null}
                    <p className="mt-1">Evidence: {item.evidence}</p>
                    <p className="mt-1">Next step: {item.next_step}</p>
                    {item.interpretation ? <p className="mt-1">Interpretation: {item.interpretation}</p> : null}
                    {editing === item.recommendation_id ? (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Input value={draft} onChange={(event) => setDraft(event.target.value)} aria-label="Edited recommendation" />
                        <Button variant="primary" disabled={busy === item.recommendation_id} onClick={() => decide(item, "edit", draft)}>Save edit</Button>
                        <Button onClick={() => setEditing("")}>Cancel</Button>
                      </div>
                    ) : (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Button disabled={!item.recommendation_id || busy === item.recommendation_id} onClick={() => decide(item, "accept")}>Accept</Button>
                        <Button disabled={!item.recommendation_id || busy === item.recommendation_id} onClick={() => decide(item, "complete")}>Mark complete</Button>
                        <Button disabled={!item.recommendation_id || busy === item.recommendation_id} onClick={() => decide(item, "reject")}>Reject</Button>
                        <Button disabled={!item.recommendation_id || busy === item.recommendation_id} onClick={() => decide(item, "defer")}>Defer 7 days</Button>
                        <Button
                          disabled={!item.recommendation_id || busy === item.recommendation_id}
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
              </ol>
            </Card>
          ))}
        </div>
      ) : (
        <Card className="mt-4">
          <p className="text-sm text-muted">No sales actions are recommended for this synthetic date.</p>
        </Card>
      )}
    </SyntheticPage>
  );
}
