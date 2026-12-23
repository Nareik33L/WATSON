import { Card, ErrorNote, Loading, PageHeader, Pill } from "@/components/ui";
import { formatWhen } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface SourceRow {
  key: string;
  name: string;
  connected: boolean;
  status: string;
  last_successful_sync: string | null;
  last_error: string;
  records_processed: number;
  checkpoint: string;
}

interface CoverageRow {
  activity_type: string;
  available: boolean;
  monitored: boolean;
  unavailable_reason: string;
  last_successful_check: string | null;
}

interface Payload {
  disclaimer: string;
  credential_backend: string;
  hubspot_token_stored: boolean;
  hubspot_connected: boolean;
  live_context_visible: boolean;
  encryption: { result: string; method: string; volume: string; checked_at: string; message: string };
  file_protection: { allowed: boolean; directory: string; directory_mode: string | null; message: string; reasons: string[] };
  cloud_sync: { result: string; path: string; method: string; message: string };
  live_gate: { reasons: string[] };
  sources: SourceRow[];
  hubspot_activity_coverage: CoverageRow[];
  hubspot_retrieval?: { status: string; complete: boolean; reason: string };
  last_hubspot_run?: { trigger: string; status: string; message: string; started_at: string | null; finished_at: string | null } | null;
}

export function SystemStatus() {
  const api = useApi<Payload>("/api/system-status");
  if (api.loading && !api.data) return <Loading label="Loading system status…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "System status could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <div>
      <PageHeader title="System status" description={data.disclaimer} />
      <p className="mb-4 text-sm text-muted">
        Credential store: {data.credential_backend}. HubSpot token stored: {data.hubspot_token_stored ? "yes" : "no"}. HubSpot connected: {data.hubspot_connected ? "yes" : "no"}. Live context visible: {data.live_context_visible ? "yes" : "no"}.
      </p>
      <Card className="mb-4">
        <h2 className="text-sm font-semibold">Disk encryption</h2>
        <p className="mt-2 text-sm">{data.encryption.message}</p>
        <p className="mt-1 text-xs text-muted">
          Result: {data.encryption.result}. Volume: {data.encryption.volume}. Method: {data.encryption.method}. Checked: {formatWhen(data.encryption.checked_at)}.
        </p>
      </Card>
      <Card className="mb-4">
        <h2 className="text-sm font-semibold">Local file protection</h2>
        <p className="mt-2 text-sm">{data.file_protection.message}</p>
        <p className="mt-1 text-xs text-muted">
          Directory: {data.file_protection.directory}. Mode: {data.file_protection.directory_mode ?? "unknown"}. Required directory mode: 0700. Database, WAL, SHM, and journal required mode: 0600.
        </p>
        {data.file_protection.reasons.length > 0 ? <p className="mt-1 text-xs text-muted">{data.file_protection.reasons.join(" ")}</p> : null}
      </Card>
      <Card className="mb-4">
        <h2 className="text-sm font-semibold">Cloud-sync check</h2>
        <p className="mt-2 text-sm">{data.cloud_sync.message}</p>
        <p className="mt-1 text-xs text-muted">
          Result: {data.cloud_sync.result}. Path: {data.cloud_sync.path}. Method: {data.cloud_sync.method}.
        </p>
      </Card>
      {data.live_gate.reasons.length > 0 ? (
        <p className="mb-4 text-sm text-muted">Live storage is blocked: {data.live_gate.reasons.join(" ")}</p>
      ) : null}
      <div className="grid gap-3 md:grid-cols-2">
        {data.sources.map((source) => (
          <Card key={source.key}>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">{source.name}</h2>
              <Pill tone={source.connected ? "good" : "warn"}>{source.connected ? "Connected" : "Disconnected"}</Pill>
            </div>
            <dl className="mt-3 space-y-1 text-xs text-muted">
              <div>Connected: {source.connected ? "yes" : "no"}</div>
              <div>Last successful sync: {formatWhen(source.last_successful_sync)}</div>
              <div>Checkpoint: {source.checkpoint || "none"}</div>
              <div>Records processed: {source.records_processed}</div>
            </dl>
          </Card>
        ))}
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">HubSpot retrieval</h2>
        <p className="mt-2 text-sm">
          Status: {data.hubspot_retrieval?.status ?? "unknown"}. Complete: {data.hubspot_retrieval?.complete ? "yes" : "no"}.
        </p>
        <p className="mt-1 text-sm text-muted">
          {data.hubspot_retrieval?.reason ?? "Retrieval status is unavailable. Missing coverage is incomplete, not proof that no activity occurred."}
        </p>
        {data.last_hubspot_run ? (
          <p className="mt-1 text-xs text-muted">
            Last run: {data.last_hubspot_run.trigger} · {data.last_hubspot_run.status}. {data.last_hubspot_run.message}
          </p>
        ) : (
          <p className="mt-1 text-xs text-muted">No HubSpot retrieval run is recorded yet.</p>
        )}
      </Card>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">HubSpot activity coverage</h2>
        <p className="mt-2 text-sm text-muted">
          Each activity type shows whether it is available and monitored, why it is unavailable, and the last successful check. Disconnected coverage is incomplete, not proof that no activity occurred.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-xs text-muted">
                <th className="py-2 pr-3 font-medium">Activity type</th>
                <th className="py-2 pr-3 font-medium">Available</th>
                <th className="py-2 pr-3 font-medium">Monitored</th>
                <th className="py-2 pr-3 font-medium">Unavailable reason</th>
                <th className="py-2 pr-3 font-medium">Last successful check</th>
              </tr>
            </thead>
            <tbody>
              {data.hubspot_activity_coverage.map((row) => (
                <tr key={row.activity_type} className="border-b border-line/70">
                  <td className="py-2 pr-3">{row.activity_type}</td>
                  <td className="py-2 pr-3">{row.available ? "yes" : "no"}</td>
                  <td className="py-2 pr-3">{row.monitored ? "yes" : "no"}</td>
                  <td className="py-2 pr-3">{row.unavailable_reason}</td>
                  <td className="py-2 pr-3">{formatWhen(row.last_successful_check)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
