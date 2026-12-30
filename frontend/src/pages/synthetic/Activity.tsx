import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Button, Card, ErrorNote, Loading, Pill } from "@/components/ui";
import { withQuery } from "@/lib/api";
import { formatWhen } from "@/lib/format";
import type { SyntheticActivity, SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface ActivityPayload extends SyntheticShell {
  items: SyntheticActivity[];
}

const MEASURES = [
  { id: "", label: "All activity" },
  { id: "customer_engagement", label: "Customer engagement" },
  { id: "internal_activity", label: "Internal sales activity" },
  { id: "record_update", label: "Record updates" },
];

export function SyntheticActivityPage() {
  const [measure, setMeasure] = useState("");
  const path = useMemo(() => withQuery("/api/synthetic/activity", measure ? `measure=${measure}` : ""), [measure]);
  const api = useApi<ActivityPayload>(path);
  if (api.loading && !api.data) return <Loading label="Loading synthetic activity…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic activity could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  const engagement = data.items.filter((item) => item.measure === "customer_engagement");
  const internal = data.items.filter((item) => item.measure === "internal_activity");
  return (
    <SyntheticPage
      title="Activity"
      description="Customer engagement and internal sales activity are listed separately. Record updates are not treated as customer contact."
      shell={data}
      onReload={api.reload}
    >
      <div className="mt-5 flex flex-wrap gap-2">
        {MEASURES.map((item) => (
          <Button key={item.id || "all"} variant={measure === item.id ? "primary" : "secondary"} onClick={() => setMeasure(item.id)}>
            {item.label}
          </Button>
        ))}
      </div>
      {measure === "" ? (
        <div className="mt-5 grid gap-4 lg:grid-cols-2">
          <ActivityCard title="Customer engagement" items={engagement} empty="No customer engagement is stored for this synthetic date." />
          <ActivityCard title="Internal sales activity" items={internal} empty="No internal sales activity is stored for this synthetic date." />
        </div>
      ) : (
        <div className="mt-5">
          <ActivityCard
            title={MEASURES.find((item) => item.id === measure)?.label ?? "Activity"}
            items={data.items}
            empty="No activity matches this filter."
          />
        </div>
      )}
    </SyntheticPage>
  );
}

function ActivityCard({ title, items, empty }: { title: string; items: SyntheticActivity[]; empty: string }) {
  return (
    <Card>
      <h2 className="text-sm font-semibold tracking-tight text-ink">{title}</h2>
      {items.length ? (
        <ul className="mt-3 divide-y divide-line">
          {items.map((item) => (
            <li key={item.id} className="py-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{item.summary || item.event_type}</span>
                <Pill tone={item.measure === "customer_engagement" ? "good" : item.measure === "internal_activity" ? "info" : "neutral"}>
                  {item.measure_label}
                </Pill>
              </div>
              <div className="mt-1 text-xs text-muted">
                {formatWhen(item.occurred_at)} · {item.source_label}
                {item.opportunity_ref ? (
                  <>
                    {" · "}
                    <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="text-accent hover:underline">
                      {item.opportunity_ref}
                    </Link>
                  </>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-muted">{empty}</p>
      )}
    </Card>
  );
}
