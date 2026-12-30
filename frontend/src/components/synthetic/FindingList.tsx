import { Link } from "react-router-dom";
import { Pill } from "@/components/ui";
import { findingTone, type SyntheticFinding } from "@/lib/synthetic";

const CATEGORY_LABEL: Record<string, string> = {
  risk: "Risk",
  overdue: "Overdue action",
  warning: "Warning",
  info: "Informational change",
};

export function FindingList({
  findings,
  empty,
  showResolved = false,
}: {
  findings: SyntheticFinding[];
  empty: string;
  showResolved?: boolean;
}) {
  const items = showResolved ? findings : findings.filter((item) => item.status !== "resolved");
  if (!items.length) return <p className="mt-3 text-sm text-muted">{empty}</p>;
  return (
    <ul className="mt-3 space-y-4">
      {items.map((item) => (
        <li key={item.id} className="rounded-lg border border-line p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone={findingTone(item.category)}>{CATEGORY_LABEL[item.category] || item.category}</Pill>
            <Pill>{`Finding ${item.status}`}</Pill>
            {item.status === "resolved" ? <Pill>Resolved</Pill> : item.surface ? <Pill tone="info">New or changed</Pill> : <Pill>Still open</Pill>}
            <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="font-medium text-accent hover:underline">
              {item.opportunity_name || item.opportunity_ref}
            </Link>
          </div>
          <p className="mt-2 font-medium">{item.what_happened}</p>
          <p className="mt-1">Why it matters: {item.why_it_matters}</p>
          <p className="mt-1">Facts: {item.facts}</p>
          <p className="mt-1">{item.possible_explanations.startsWith("Possible explanations") ? item.possible_explanations : `Possible explanations: ${item.possible_explanations}`}</p>
          <p className="mt-1">Action to consider: {item.action}</p>
          <p className="mt-1">If left unresolved: {item.consequence}</p>
          <p className="mt-1 text-xs text-muted">Evidence: {item.evidence}{item.evidence_ids ? ` · ${item.evidence_ids}` : ""}</p>
        </li>
      ))}
    </ul>
  );
}
