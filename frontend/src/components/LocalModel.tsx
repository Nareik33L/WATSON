import { Notice } from "@/components/ui";
import type { LocalModel } from "@/lib/types";

export function LocalModelNotice({ status }: { status?: LocalModel | null }) {
  if (!status) return null;
  const calm = status.state === "ready" || status.state === "result";
  const result = status.result;
  return (
    <div className="mb-4" data-testid="local-model">
      <Notice tone={calm ? "good" : "warn"}>{status.message}</Notice>
      {result?.probability !== undefined ? (
        <p className="mt-2 text-sm text-ink">
          Local model: {result.probability}% · {result.confidence}. {result.assumption}
        </p>
      ) : null}
      {result?.summary ? <p className="mt-2 text-sm text-ink">{result.summary}</p> : null}
      {result?.caution ? <p className="mt-1 text-xs text-muted">{result.caution}</p> : null}
    </div>
  );
}
