import { useState } from "react";
import { useWorkspace } from "@/components/layout/AppShell";
import { Button, Card, Dialog, ErrorNote, Input, Loading, Notice, PageHeader, Select } from "@/components/ui";
import { sendJson } from "@/lib/api";
import type { LocalModel } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface SettingsPayload {
  user: { name: string; email: string; role: string };
  organisation: { name: string };
  database: string;
  database_file: string;
  encryption: string;
  external_ai: string;
  live_integrations: string;
  poll_interval_minutes: number;
  poll_note: string;
  privacy: string[];
  ollama_model: string;
  ai_model?: string;
  ai_provider?: string;
  ai_deployment?: string;
  local_model?: LocalModel;
  hubspot_token_stored?: boolean;
  hubspot_connected?: boolean;
  encryption_result?: string;
  credential_backend?: string;
  token_save_allowed?: boolean;
  token_save_reasons?: string[];
  live_context_visible?: boolean;
}

export function SettingsPage() {
  const api = useApi<SettingsPayload>("/api/settings");
  const { reloadMeta } = useWorkspace();
  const [minutes, setMinutes] = useState<string | null>(null);
  const [model, setModel] = useState<string | null>(null);
  const [token, setToken] = useState("");
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);

  async function save() {
    setError("");
    try {
      const result = await sendJson<SettingsPayload>("/api/settings", "PATCH", {
        poll_interval_minutes: Number(minutes ?? api.data?.poll_interval_minutes ?? 15),
      });
      setBanner("Saved locally. Polling is not running.");
      setMinutes(String(result.poll_interval_minutes));
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The setting was not saved.");
    }
  }

  async function saveModel() {
    setError("");
    try {
      const chosen = model ?? api.data?.ollama_model ?? "";
      const result = await sendJson<SettingsPayload>("/api/settings", "PATCH", { model: chosen });
      setBanner(chosen ? `Using ${result.ollama_model}. Nothing was downloaded.` : "No local model is selected.");
      setModel(result.ollama_model);
      api.reload();
      reloadMeta();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The model was not saved.");
    }
  }

  async function saveToken() {
    setError("");
    try {
      await sendJson("/api/settings", "PATCH", { hubspot_token: token });
      setToken("");
      setBanner("HubSpot token stored in the operating-system credential store.");
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The token was not saved.");
    }
  }

  async function clearToken() {
    setError("");
    try {
      await sendJson("/api/settings", "PATCH", { hubspot_token: "" });
      setToken("");
      setBanner("HubSpot token removed from the operating-system credential store.");
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The token was not removed.");
    }
  }

  async function refreshHubSpot() {
    setError("");
    try {
      const result = await sendJson<{ message: string; stored: boolean }>("/api/hubspot/refresh", "POST");
      setBanner(result.message);
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "HubSpot was not refreshed.");
    }
  }

  async function reset() {
    await sendJson("/api/demo/reset", "POST");
    window.location.assign("/");
  }

  if (api.loading && !api.data) return <Loading label="Loading settings…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Settings could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  const value = minutes ?? String(data.poll_interval_minutes);
  const installed = data.local_model?.installed ?? [];
  const selected = model ?? data.ollama_model ?? "";
  return (
    <div>
      <PageHeader title="Settings" description="This prototype is a single local workspace. It does not ask you to sign in." />
      {banner ? <div className="mb-3"><Notice tone="good">{banner}</Notice></div> : null}
      {error ? <div className="mb-3"><ErrorNote message={error} /></div> : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Demo profile</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div><dt className="text-xs text-muted">Name</dt><dd>{data.user.name}</dd></div>
            <div><dt className="text-xs text-muted">Email</dt><dd>{data.user.email}</dd></div>
            <div><dt className="text-xs text-muted">Role</dt><dd>{data.user.role}</dd></div>
            <div><dt className="text-xs text-muted">Workspace</dt><dd>{data.organisation.name}</dd></div>
          </dl>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Local data</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div><dt className="text-xs text-muted">Database</dt><dd>{data.database} · {data.database_file}</dd></div>
            <div><dt className="text-xs text-muted">Encryption</dt><dd>{data.encryption}</dd></div>
            <div><dt className="text-xs text-muted">External AI</dt><dd>{data.external_ai}</dd></div>
            <div><dt className="text-xs text-muted">Live integrations</dt><dd>{data.live_integrations}</dd></div>
          </dl>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Local model</h2>
          <p className="mt-2 text-sm text-muted">
            Provider {data.local_model?.provider || data.ai_provider || "ollama"}
            {data.ai_deployment || data.local_model ? ` · ${data.ai_deployment || "development"}` : ""}.
            Runtime and model selection stay on this machine and are not Helios sales data.
          </p>
          <p className="mt-2 text-sm text-muted">{data.local_model?.message}</p>
          {installed.length > 0 ? (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Select aria-label="Installed local model" value={selected} onChange={(event) => setModel(event.target.value)} className="min-w-[16rem]">
                <option value="">Choose an installed model</option>
                {installed.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </Select>
              <Button variant="primary" onClick={() => void saveModel()} disabled={!selected}>Use this model</Button>
            </div>
          ) : (
            <p className="mt-3 text-sm text-ink">The dashboard stays available. This app will not download a model.</p>
          )}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">HubSpot token</h2>
          <p className="mt-2 text-sm text-muted">
            {data.hubspot_token_stored ? `A token is stored in the ${data.credential_backend ?? "unknown"} credential store.` : "No HubSpot token is stored."} Live HubSpot credentials use the operating-system credential store only. Token saving is refused unless the volume is confirmed encrypted, the OS credential store is available, and local file protections are valid.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Input
              type="password"
              autoComplete="off"
              aria-label="HubSpot private app token"
              value={token}
              placeholder={data.hubspot_token_stored ? "Token stored locally" : "Private app token"}
              onChange={(event) => setToken(event.target.value)}
              className="max-w-md"
            />
            <Button variant="primary" onClick={() => void saveToken()} disabled={!token.trim()}>Save token</Button>
            {data.hubspot_token_stored ? <Button onClick={() => void clearToken()}>Remove token</Button> : null}
            <Button onClick={() => void refreshHubSpot()}>Refresh HubSpot</Button>
          </div>
          <p className="mt-2 text-xs text-muted">Encryption result: {data.encryption_result ?? "unknown"}. Credential store: {data.credential_backend ?? "unknown"}. Token save allowed: {data.token_save_allowed ? "yes" : "no"}. Live context visible: {data.live_context_visible ? "yes" : "no"}.</p>
          {!data.token_save_allowed && data.token_save_reasons?.length ? <p className="mt-1 text-xs text-muted">{data.token_save_reasons.join(" ")}</p> : null}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Future poll interval</h2>
          <p className="mt-2 text-sm text-muted">{data.poll_note}</p>
          <div className="mt-3 flex items-center gap-2">
            <Input type="number" min={5} max={1440} aria-label="Poll interval minutes" value={value} onChange={(event) => setMinutes(event.target.value)} className="max-w-[8rem]" />
            <span className="text-sm text-muted">minutes</span>
            <Button variant="primary" onClick={() => void save()}>Save</Button>
          </div>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Privacy</h2>
          <ul className="mt-3 list-disc space-y-2 pl-4 text-sm text-muted">
            {data.privacy.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="text-sm font-semibold">Reset demo data</h2>
        <p className="mt-2 text-sm text-muted">Replace the fictional portfolio with a fresh copy. Decisions you made in this prototype are cleared. Live data is not involved.</p>
        <Button className="mt-3" variant="danger" onClick={() => setConfirm(true)}>Reset demo data</Button>
      </Card>
      <Dialog open={confirm} title="Reset the demo portfolio?" onClose={() => setConfirm(false)}>
        <p className="text-sm text-muted">This clears local decisions in the demo database and loads the fictional portfolio again.</p>
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => setConfirm(false)}>Cancel</Button>
          <Button variant="danger" onClick={() => void reset()}>Reset</Button>
        </div>
      </Dialog>
    </div>
  );
}
