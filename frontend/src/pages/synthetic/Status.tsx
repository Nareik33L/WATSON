import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading, Pill } from "@/components/ui";
import { formatWhen } from "@/lib/format";
import type { SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface StatusPayload extends SyntheticShell {
  sources: {
    key: string;
    name: string;
    status: string;
    records_processed: number;
    last_success_at: string;
    last_error: string;
    checkpoint: string;
    last_run: string;
  }[];
  excel_warning_count: number;
  excel_warning_rows: number;
  matching: { strong: number; suggested: number; confirmed: number; conflict: number; unmatched: number };
  hubspot_connected: boolean;
  onedrive_connected: boolean;
  graph_connected: boolean;
  live_hidden: boolean;
  processing_note: string;
}

export function SyntheticStatusPage() {
  const api = useApi<StatusPayload>("/api/synthetic/status");
  if (api.loading && !api.data) return <Loading label="Loading synthetic system status…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic system status could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <SyntheticPage
      title="System status"
      description="Synthetic environment, local data sources, last refresh, workbook version, timeline, and processing status."
      shell={data}
      onReload={api.reload}
    >
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Environment</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div><dt className="text-xs text-muted">Organisation</dt><dd>{data.organisation_id}</dd></div>
            <div><dt className="text-xs text-muted">Data origin</dt><dd>{data.data_origin}</dd></div>
            <div><dt className="text-xs text-muted">Loaded</dt><dd>{data.loaded ? "Yes" : "Not loaded"}</dd></div>
            <div><dt className="text-xs text-muted">Synthetic date</dt><dd>{data.current_date}</dd></div>
            <div><dt className="text-xs text-muted">Workbook version</dt><dd>{data.workbook_version || "Not loaded"}{data.workbook_label ? ` · ${data.workbook_label}` : ""}</dd></div>
          </dl>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Connections</h2>
          <ul className="mt-3 space-y-2 text-sm">
            <li>HubSpot: <Pill tone="neutral">{data.hubspot_connected ? "Connected" : "Not connected"}</Pill></li>
            <li>OneDrive: <Pill tone="neutral">{data.onedrive_connected ? "Connected" : "Not connected"}</Pill></li>
            <li>Microsoft Graph: <Pill tone="neutral">{data.graph_connected ? "Connected" : "Not connected"}</Pill></li>
            <li>Live data: <Pill tone="warn">{data.live_hidden ? "Hidden" : "Visible"}</Pill></li>
          </ul>
          <p className="mt-3 text-xs text-muted">{data.processing_note}</p>
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Data sources</h2>
        <ul className="mt-3 space-y-3 text-sm">
          {data.sources.map((source) => (
            <li key={source.key} className="rounded-lg border border-line p-3">
              <div className="font-medium">{source.name}</div>
              <div className="text-muted">Status {source.status}. Records processed {source.records_processed}. Last refresh {formatWhen(source.last_success_at) }.</div>
              {source.last_error ? <div className="text-bad">{source.last_error}</div> : null}
              {source.last_run ? <div className="text-xs text-muted">{source.last_run}</div> : null}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-sm text-muted">
          Stored Excel validation warnings: {data.excel_warning_count} across {data.excel_warning_rows} rows.
        </p>
      </Card>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Matching</h2>
        <p className="mt-3 text-sm">
          Strong {data.matching.strong}. Suggested {data.matching.suggested}. Confirmed {data.matching.confirmed}. Conflict {data.matching.conflict}. Unmatched {data.matching.unmatched}.
        </p>
      </Card>
    </SyntheticPage>
  );
}
