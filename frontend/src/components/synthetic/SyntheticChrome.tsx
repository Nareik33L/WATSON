import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button, Card, ErrorNote, Notice } from "@/components/ui";
import { sendJson } from "@/lib/api";
import type { SyntheticShell } from "@/lib/synthetic";

export function SyntheticPage({
  title,
  description,
  shell,
  onReload,
  children,
}: {
  title: string;
  description: string;
  shell: SyntheticShell;
  onReload: () => void;
  children: ReactNode;
}) {
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-sky-800" data-testid="synthetic-label">
        Synthetic Sales Environment
      </p>
      <h1 className="mt-2 text-[1.75rem] font-semibold tracking-tight text-ink">{title}</h1>
      <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">{description}</p>
      <p className="mt-2 text-xs leading-5 text-muted">
        Synthetic date {shell.current_date}. Workbook {shell.workbook_version || "not loaded"}
        {shell.workbook_label ? ` · ${shell.workbook_label}` : ""}. {shell.real_clock_note}
      </p>
      <SyntheticTimelineStrip loaded={shell.loaded} onReload={onReload} />
      {!shell.loaded ? <SyntheticEmpty message={shell.empty_message} onReload={onReload} /> : children}
    </div>
  );
}

export function SyntheticEmpty({ message, onReload }: { message: string; onReload: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function start() {
    setBusy(true);
    setError("");
    try {
      await sendJson("/api/synthetic/timeline/start", "POST");
      window.dispatchEvent(new Event("synthetic-refresh"));
      onReload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The synthetic demonstration did not start.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card className="mt-6">
      <Notice tone="info">{message}</Notice>
      {error ? <div className="mt-3"><ErrorNote message={error} /></div> : null}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="primary" disabled={busy} onClick={() => void start()}>
          Start synthetic demonstration
        </Button>
        <Link to="/synthetic/timeline" className="inline-flex h-10 items-center text-sm text-accent hover:underline">
          Open the timeline
        </Link>
      </div>
    </Card>
  );
}

export function SyntheticTimelineStrip({ loaded, onReload }: { loaded: boolean; onReload: () => void }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  async function run(path: string, body?: unknown) {
    setBusy(path);
    setError("");
    try {
      await sendJson(path, "POST", body);
      window.dispatchEvent(new Event("synthetic-refresh"));
      onReload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The synthetic timeline did not update.");
    } finally {
      setBusy("");
    }
  }
  return (
    <div className="mt-5 rounded-2xl border border-line bg-white px-4 py-3 shadow-card">
      <div className="flex flex-wrap items-center gap-2">
        <Link to="/synthetic/timeline" className="mr-1 text-sm font-medium text-accent hover:underline">
          Timeline
        </Link>
        <Button disabled={!loaded || Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/advance", { days: 7 })}>
          Advance 7 days
        </Button>
        <Button variant="danger" disabled={Boolean(busy)} onClick={() => void run("/api/synthetic/timeline/reset")}>
          Reset demonstration
        </Button>
      </div>
      {error ? <p className="mt-2 text-sm text-bad">{error}</p> : null}
    </div>
  );
}

export function FactBlock({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs font-medium uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-sm leading-6 text-ink">{value || "—"}</div>
    </div>
  );
}
