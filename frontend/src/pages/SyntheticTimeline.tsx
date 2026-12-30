import { useState } from "react";
import { Button, Card, ErrorNote, Loading, Notice, PageHeader, Pill } from "@/components/ui";
import { sendJson } from "@/lib/api";
import { useApi } from "@/lib/useApi";

interface TimelineEvent {
  id: string;
  date: string;
  kind: string;
  label: string;
}

interface Scenario {
  id: string;
  label: string;
  ready: boolean;
  detail: string;
}

interface AttentionItem {
  id: string;
  label: string;
  detail: string;
}

interface TimelinePayload {
  label: string;
  start_date: string;
  current_date: string;
  workbook_version: string;
  workbook_label: string;
  loaded: boolean;
  real_clock_note: string;
  last_advance_amount: number;
  last_advance_unit: string;
  released_events: TimelineEvent[];
  upcoming_events: TimelineEvent[];
  scenarios: Scenario[];
  attention: AttentionItem[];
  discrepancies: { new: number; existing: number; changed: number; resolved: number; open: number };
  recommendations: number;
  activities: number;
  cockpit_note: string;
}

export function SyntheticTimelinePage() {
  const api = useApi<TimelinePayload>("/api/synthetic/timeline");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function run(path: string, body?: unknown) {
    setError("");
    setBusy(path);
    try {
      await sendJson<TimelinePayload>(path, "POST", body);
      window.dispatchEvent(new Event("synthetic-refresh"));
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The synthetic timeline did not update.");
    } finally {
      setBusy("");
    }
  }

  if (api.loading && !api.data) return <Loading label="Loading the synthetic timeline…" />;
  if (api.error || !api.data) {
    return <ErrorNote message={api.error ?? "The synthetic timeline could not be loaded."} onRetry={api.reload} />;
  }
  const data = api.data;
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-sky-800">Synthetic Sales Environment</p>
      <PageHeader
        title="Synthetic timeline"
        description="Advance the fictional sales demonstration by days or weeks. This control writes only to the synthetic organisation."
      />
      <div className="mb-4">
        <Notice tone="info">
          {data.label}. Current synthetic date {data.current_date}. Workbook {data.workbook_version || "not loaded"}
          {data.workbook_label ? ` · ${data.workbook_label}` : ""}. {data.real_clock_note}
        </Notice>
      </div>
      {error ? <div className="mb-3"><ErrorNote message={error} /></div> : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Demonstration clock</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div><dt className="text-xs text-muted">Synthetic start date</dt><dd>{data.start_date}</dd></div>
            <div><dt className="text-xs text-muted">Current synthetic date</dt><dd className="text-lg font-semibold">{data.current_date}</dd></div>
            <div><dt className="text-xs text-muted">Workbook version</dt><dd>{data.workbook_version || "Not loaded"}{data.workbook_label ? ` · ${data.workbook_label}` : ""}</dd></div>
            <div>
              <dt className="text-xs text-muted">Last advance</dt>
              <dd>{data.last_advance_amount ? `${data.last_advance_amount} ${data.last_advance_unit}` : "None"}</dd>
            </div>
          </dl>
          <div className="mt-4 flex flex-wrap gap-2">
            {!data.loaded ? (
              <Button variant="primary" disabled={Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/start")}>
                Start demonstration
              </Button>
            ) : null}
            <Button disabled={!data.loaded || Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/advance", { days: 1 })}>
              Advance 1 day
            </Button>
            <Button disabled={!data.loaded || Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/advance", { days: 7 })}>
              Advance 7 days
            </Button>
            <Button disabled={!data.loaded || Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/advance", { weeks: 1 })}>
              Advance 1 week
            </Button>
            <Button disabled={!data.loaded || Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/advance", { weeks: 2 })}>
              Advance 2 weeks
            </Button>
            <Button variant="danger" disabled={Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/reset")}>
              Reset to start
            </Button>
          </div>
          <p className="mt-3 text-xs text-muted">{data.cockpit_note}</p>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">What needs attention on this date</h2>
          {data.attention.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.attention.map((item) => (
                <li key={item.id}>
                  <div className="font-medium">{item.label}</div>
                  <div className="text-muted">{item.detail}</div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">
              {data.loaded ? "No stale or overdue attention items on this synthetic date." : "Start the demonstration to load the fictional sources."}
            </p>
          )}
          <p className="mt-3 text-xs text-muted">
            Open discrepancies: {data.discrepancies.open}. New {data.discrepancies.new}, existing {data.discrepancies.existing}, changed {data.discrepancies.changed}. Recommendations: {data.recommendations}. Activities: {data.activities}.
          </p>
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Demonstration scenarios</h2>
        <ul className="mt-3 space-y-3">
          {data.scenarios.map((item) => (
            <li key={item.id} className="flex flex-wrap items-start justify-between gap-2 text-sm">
              <div>
                <div className="font-medium">{item.label}</div>
                <div className="text-muted">{item.detail}</div>
              </div>
              <Pill tone={item.ready ? "good" : "neutral"}>{item.ready ? "Visible now" : "Not yet"}</Pill>
            </li>
          ))}
        </ul>
      </Card>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Released on this date</h2>
          <EventList items={data.released_events} empty="No scheduled demonstration events have been released yet." />
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Still upcoming</h2>
          <EventList items={data.upcoming_events} empty="Every scheduled demonstration event has been reached." />
        </Card>
      </div>
    </div>
  );
}

function EventList({ items, empty }: { items: TimelineEvent[]; empty: string }) {
  if (!items.length) return <p className="mt-3 text-sm text-muted">{empty}</p>;
  return (
    <ul className="mt-3 space-y-2 text-sm">
      {items.map((item) => (
        <li key={item.id}>
          <div className="font-medium">{item.label}</div>
          <div className="text-xs text-muted">{item.date} · {item.kind.replaceAll("_", " ")}</div>
        </li>
      ))}
    </ul>
  );
}
