import { Link } from "react-router-dom";
import { Card, ErrorNote, Loading, Notice, PageHeader } from "@/components/ui";
import { useApi } from "@/lib/useApi";

export interface RealFeedPayload {
  connected: boolean;
  label: string;
  status: string;
  message: string;
  connections: { key: string; name: string; connected: boolean; status: string; detail: string }[];
  email_folder: {
    path: string;
    empty: boolean;
    file_count: number;
    files: { name: string; size_bytes: number; modified_at: string }[];
    contents_read: boolean;
    note: string;
  };
  today_empty_message: string;
}

export function RealFeedTodayPage() {
  const api = useApi<RealFeedPayload>("/api/real-feed");
  if (api.loading && !api.data) return <Loading label="Checking the real feed…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The real feed status could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <div>
      <PageHeader
        title="Today"
        description="Real feed. CRM connections and the email folder stay separate from synthetic data."
      />
      <Notice tone="warn">{data.message}</Notice>
      <Card className="mt-6 max-w-3xl">
        <p className="text-base font-semibold tracking-tight text-ink">Real feed is not connected</p>
        <p className="mt-2 text-sm leading-6 text-muted">{data.today_empty_message}</p>
        <p className="mt-3 text-sm leading-6 text-muted">
          Synthetic Today stays on the Synthetic side of the toggle. Nothing here is mixed with synthetic records.
        </p>
      </Card>
      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold tracking-tight text-ink">CRM connections</h2>
          <ul className="mt-3 space-y-3">
            {data.connections.map((item) => (
              <li key={item.key} className="text-sm">
                <div className="font-medium text-ink">{item.name}</div>
                <div className="text-muted">{item.connected ? "Connected" : "Not connected"}</div>
                <p className="mt-1 text-muted">{item.detail}</p>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold tracking-tight text-ink">Email folder</h2>
          <p className="mt-2 text-sm leading-6 text-muted">
            Local folder for files you add later. It is empty until then. Sales OS lists file names only and does not open email contents.
          </p>
          <p className="mt-3 break-all text-xs text-muted">{data.email_folder.path}</p>
          <p className="mt-2 text-sm text-ink">
            {data.email_folder.empty ? "No files in the folder." : `${data.email_folder.file_count} file${data.email_folder.file_count === 1 ? "" : "s"} in the folder.`}
          </p>
          <Link to="/real/email" className="mt-4 inline-flex text-sm font-medium text-accent hover:underline">
            Open email folder
          </Link>
        </Card>
      </div>
    </div>
  );
}

export function RealEmailFolderPage() {
  const api = useApi<RealFeedPayload>("/api/real-feed");
  if (api.loading && !api.data) return <Loading label="Loading the email folder…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "The email folder could not be loaded."} onRetry={api.reload} />;
  const folder = api.data.email_folder;
  return (
    <div>
      <PageHeader
        title="Email folder"
        description="Local files for the real feed. Empty until you add files. Contents are not opened."
      />
      <Notice tone="warn">The real feed is not connected. This folder is local only.</Notice>
      <Card className="mt-6">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">Folder</p>
        <p className="mt-1 break-all text-sm text-ink">{folder.path}</p>
        <p className="mt-3 text-sm text-muted">{folder.note}</p>
        {folder.empty ? (
          <p className="mt-5 text-sm text-muted">No files yet. Add email files to this folder when you are ready.</p>
        ) : (
          <ul className="mt-5 divide-y divide-line">
            {folder.files.map((item) => (
              <li key={item.name} className="py-3 text-sm">
                <div className="font-medium text-ink">{item.name}</div>
                <div className="text-xs text-muted">{item.size_bytes} bytes</div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
