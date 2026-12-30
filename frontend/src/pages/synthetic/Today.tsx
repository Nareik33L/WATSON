import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading, Pill } from "@/components/ui";
import type { SyntheticShell, SyntheticTodayAction, SyntheticTodayGroup } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface TodayPayload extends SyntheticShell {
  question: string;
  control_note: string;
  actions: SyntheticTodayAction[];
  groups: SyntheticTodayGroup[];
}

export function SyntheticTodayPage() {
  const api = useApi<TodayPayload>("/api/synthetic/today");
  if (api.loading && !api.data) return <Loading label="Loading the synthetic portfolio…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The synthetic today view could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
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
      {data.groups.length ? (
        <div className="mt-4 space-y-4">
          {data.groups.map((group) => (
            <Card key={group.id}>
              <h2 className="text-sm font-semibold">{group.label}</h2>
              <ol className="mt-3 space-y-4">
                {group.items.map((item, index) => (
                  <li key={item.id} className="rounded-lg border border-line p-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <Pill tone={group.id === "overdue" ? "bad" : group.id === "do_today" ? "warn" : "info"}>{index + 1}</Pill>
                      <span className="font-medium">{item.what_to_do}</span>
                    </div>
                    <p className="mt-2">
                      <Link to={`/synthetic/opportunities/${encodeURIComponent(item.opportunity_ref)}`} className="font-medium text-accent hover:underline">
                        {item.customer_name} · {item.opportunity_name}
                      </Link>
                    </p>
                    <p className="mt-1">Why now: {item.why_now}</p>
                    <p className="mt-1">Evidence: {item.evidence}</p>
                    <p className="mt-1">Next step: {item.next_step}</p>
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
