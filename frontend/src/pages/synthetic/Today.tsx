import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Button, Card, ErrorNote, Loading } from "@/components/ui";
import { sendJson } from "@/lib/api";
import type { SyntheticShell, SyntheticTodayAction, SyntheticTodayGroup } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface TodayPayload extends SyntheticShell {
  question: string;
  control_note: string;
  ai_state?: string;
  actions: SyntheticTodayAction[];
  groups: SyntheticTodayGroup[];
}

export function SyntheticTodayPage() {
  const api = useApi<TodayPayload>("/api/synthetic/today");
  const [busy, setBusy] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const aiState = api.data?.ai_state;
  useEffect(() => {
    if (aiState !== "processing" && aiState !== "busy") return;
    const timer = window.setInterval(() => api.reload(), 800);
    return () => window.clearInterval(timer);
  }, [aiState]);
  if (api.loading && !api.data) return <Loading label="Loading the synthetic portfolio…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The synthetic today view could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  const items = data.groups.flatMap((group) => group.items);

  async function decide(item: SyntheticTodayAction, decision: "accept" | "reject") {
    if (!item.recommendation_id) return;
    setBusy(item.recommendation_id);
    setDecisionError("");
    try {
      await sendJson(`/api/synthetic/today/actions/${item.recommendation_id}/decision`, "POST", {
        decision,
      });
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
      {decisionError ? <p className="mt-2 text-sm text-bad">{decisionError}</p> : null}
      {items.length ? (
        <ol className="mt-4 space-y-3">
          {items.map((item) => (
            <li key={item.recommendation_id || item.id}>
              <Card>
                <p className="text-sm font-medium text-ink">{item.what_to_do}</p>
                <p className="mt-2 text-sm text-ink">
                  <span className="font-medium">Why: </span>
                  {item.why_now}
                </p>
                <p className="mt-2">
                  <Link
                    to={`/synthetic/opportunities/${encodeURIComponent(item.opportunity_ref)}`}
                    className="text-sm text-accent hover:underline"
                  >
                    {item.customer_name} · {item.opportunity_name}
                  </Link>
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button
                    variant="primary"
                    disabled={!item.recommendation_id || busy === item.recommendation_id}
                    onClick={() => void decide(item, "accept")}
                  >
                    Accept
                  </Button>
                  <Button
                    disabled={!item.recommendation_id || busy === item.recommendation_id}
                    onClick={() => void decide(item, "reject")}
                  >
                    Not accept
                  </Button>
                </div>
              </Card>
            </li>
          ))}
        </ol>
      ) : (
        <Card className="mt-4">
          <p className="text-sm text-muted">No sales actions are recommended for this synthetic date.</p>
        </Card>
      )}
    </SyntheticPage>
  );
}
