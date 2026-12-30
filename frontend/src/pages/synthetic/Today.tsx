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
      <p className="mt-4 max-w-3xl text-sm leading-6 text-muted">
        {data.control_note || "Sales OS recommends and organises this work. It does not contact the customer or change HubSpot or Excel."}
      </p>
      {decisionError ? <p className="mt-3 text-sm text-bad">{decisionError}</p> : null}
      {items.length ? (
        <ol className="mt-6 max-w-3xl space-y-4">
          {items.map((item) => (
            <li key={item.recommendation_id || item.id}>
              <Card className="border-l-4 border-l-navy-700 p-5 sm:p-6">
                <p className="text-base font-semibold leading-6 tracking-tight text-ink">{item.what_to_do}</p>
                <p className="mt-3 text-[15px] leading-7 text-ink">
                  <span className="font-medium text-muted">Why: </span>
                  {item.why_now}
                </p>
                <p className="mt-3">
                  <Link
                    to={`/synthetic/opportunities/${encodeURIComponent(item.opportunity_ref)}`}
                    className="text-sm font-medium text-accent hover:underline"
                  >
                    {item.customer_name} · {item.opportunity_name}
                  </Link>
                </p>
                <div className="mt-5 flex flex-wrap gap-2">
                  <Button
                    variant="primary"
                    className="min-w-[7.5rem]"
                    disabled={!item.recommendation_id || busy === item.recommendation_id}
                    onClick={() => void decide(item, "accept")}
                  >
                    Accept
                  </Button>
                  <Button
                    className="min-w-[7.5rem]"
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
        <Card className="mt-6 max-w-3xl">
          <p className="text-sm leading-6 text-muted">No sales actions are recommended for this synthetic date.</p>
        </Card>
      )}
    </SyntheticPage>
  );
}
