export interface SyntheticShell {
  organisation_id: string;
  data_origin: string;
  environment: string;
  label: string;
  loaded: boolean;
  current_date: string;
  start_date: string;
  workbook_version: string;
  workbook_label: string;
  real_clock_note: string;
  disclaimer: string;
  empty_message: string;
}

export interface SyntheticOpportunity {
  id: string;
  name: string;
  company_name: string;
  customer_id: string;
  hubspot_ref: string;
  excel_ref: string;
  hubspot: boolean;
  excel: boolean;
  source_label: string;
  stage: string;
  excel_stage: string;
  value: string;
  excel_value: string;
  currency: string;
  owner: string;
  excel_owner: string;
  close_date: string;
  excel_close_date: string;
  closed: boolean;
  match_state: string;
  rule_id: string;
  match_evidence: string;
  match_confidence: string;
  last_customer_engagement_at: string;
  last_internal_activity_at: string;
  last_progression_at: string;
  last_record_update_at: string;
  outstanding_action_status: string;
  coverage: string;
  data_origin: string;
}

export interface SyntheticActivity {
  id: string;
  source_event_id: string;
  occurred_at: string;
  event_type: string;
  measure: string;
  measure_label: string;
  customer_ref: string;
  opportunity_ref: string;
  summary: string;
  source_system: string;
  source_label: string;
  source_reference: string;
}

export interface SyntheticDiscrepancy {
  id: string;
  hubspot_ref: string;
  excel_ref: string;
  opportunity_name?: string;
  field_name: string;
  hubspot_value: string;
  excel_value: string;
  what_differs: string;
  why_it_matters: string;
  review_action: string;
  supporting_evidence: string;
  facts: string;
  possible_explanations: string;
  status: string;
  neither_source_correct: boolean;
}

export interface SyntheticRecommendation {
  id: string;
  opportunity_ref: string;
  opportunity_name?: string;
  customer_ref: string;
  text: string;
  facts: string;
  possible_explanations: string;
  review_next: string;
  why_it_matters: string;
  evidence_ids: string;
  status: string;
}

export interface SyntheticChange {
  id: string;
  source_system: string;
  source_label: string;
  opportunity_ref: string;
  opportunity_name?: string;
  field_name: string;
  previous_value: string;
  current_value: string;
  changed_at: string;
  workbook_version: string;
  evidence: string;
  kind?: string;
  engagement_note?: string;
}

export interface SyntheticTodayAction {
  id: string;
  group: string;
  group_label: string;
  priority: number;
  what_to_do: string;
  customer_name: string;
  opportunity_name: string;
  opportunity_ref: string;
  opportunity_id: string;
  why_now: string;
  evidence: string;
  evidence_ids: string;
  next_step: string;
  finding_ids: string[];
  finding_kinds: string[];
  due_date: string;
  close_date: string;
  control_note: string;
  data_origin: string;
  recommendation_id?: string;
  original_text?: string;
  edited?: boolean;
  status?: string;
  facts?: string;
  interpretation?: string;
  reconsideration_note?: string;
  ai_rewritten?: boolean;
  issue?: string;
}

export interface SyntheticTodayGroup {
  id: string;
  label: string;
  items: SyntheticTodayAction[];
}

export interface SyntheticFinding {
  id: string;
  identity_key: string;
  kind: string;
  category: string;
  status: string;
  surface: boolean;
  opportunity_ref: string;
  opportunity_name: string;
  what_happened: string;
  why_it_matters: string;
  evidence: string;
  evidence_ids: string;
  action: string;
  consequence: string;
  facts: string;
  possible_explanations: string;
  first_seen_date: string;
  last_seen_date: string;
  resolved_date: string;
  data_origin: string;
  neither_source_correct: boolean;
}

export function findingTone(category: string): "good" | "warn" | "bad" | "info" | "neutral" {
  if (category === "risk" || category === "overdue") return "bad";
  if (category === "warning") return "warn";
  if (category === "info") return "info";
  return "neutral";
}

export function money(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(amount)) return String(value);
  return new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 }).format(amount);
}

export function matchTone(state: string): "good" | "warn" | "bad" | "info" | "neutral" {
  if (state === "strong" || state === "confirmed") return "good";
  if (state === "suggested") return "warn";
  if (state === "conflict") return "bad";
  return "neutral";
}
