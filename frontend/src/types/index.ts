export type Severity = "info" | "low" | "medium" | "high" | "critical";
export type Confidence = "low" | "medium" | "high";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: "admin" | "analyst" | "viewer";
  tenant_id: number;
  tenant_name: string;
}

export interface Entities {
  campaign_id?: string | null;
  campaign_name?: string | null;
  advertiser_id?: string | null;
  advertiser_name?: string | null;
  publisher_id?: string | null;
  publisher_name?: string | null;
  click_id?: string | null;
  transaction_id?: string | null;
}

export interface Evidence {
  source: string;
  reference: string;
  label: string;
  kind: "fact" | "hypothesis";
  observed_at?: string | null;
  data: Record<string, unknown>;
}

export interface LifecycleCheck {
  step: number;
  key: string;
  title: string;
  status: "pass" | "fail" | "warn" | "skip" | "unknown";
  detail: string;
  timestamp?: string | null;
  evidence_refs: string[];
}

export interface Issue {
  code: string;
  category: string;
  title: string;
  description: string;
  severity: Severity;
  kind: "fact" | "hypothesis";
  evidence_refs: string[];
}

export interface Hypothesis {
  cause: string;
  confidence: Confidence;
  supporting_evidence: string[];
  rationale?: string;
  contradicting_evidence?: string[];
  how_to_confirm?: string;
  confidence_capped?: boolean;
}

export interface NextStep {
  action: string;
  purpose: string;
  priority: "high" | "medium" | "low";
}

export interface Correlation {
  id: string;
  title: string;
  statement: string;
  strength: "strong" | "moderate" | "weak";
  supports: string[];
  contradicts: string[];
  data: Record<string, unknown>;
}

export interface RootCause {
  summary: string;
  confirmed_facts: string[];
  probable_causes: Hypothesis[];
  alternative_explanations: string[];
  missing_evidence: string[];
  recommended_actions: string[];
  confidence: Confidence;
  assumptions?: string[];
  next_steps?: NextStep[];
  correlations_used?: string[];
  confidence_rationale?: string;
  evidence_strength?: number | null;
}

export interface AIAttribution {
  source: "demo" | "claude" | "claude_error_fallback_demo";
  model?: string | null;
  note: string;
  usage?: Record<string, number> | null;
}

export interface Investigation {
  id?: string | null;
  conversation_id?: string | null;
  query?: string;
  intent: string;
  workflow: string;
  title: string;
  summary: string;
  entities: Entities;
  severity: Severity;
  confidence: Confidence;
  issue_category?: string | null;
  issues: Issue[];
  checks: LifecycleCheck[];
  evidence: Evidence[];
  correlations?: Correlation[];
  metrics: Record<string, unknown>;
  tables: Record<string, Record<string, unknown>[]>;
  root_cause?: RootCause | null;
  recommended_actions: string[];
  timestamps: Record<string, string | null>;
  ai?: AIAttribution | null;
  data_origin: string;
  created_at?: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface CampaignRow {
  campaign_id: string;
  name: string;
  advertiser_id: string;
  advertiser_name: string;
  payout_model: string;
  status: "healthy" | "warning" | "critical" | "insufficient_data";
  health_score: number | null;
  clicks: number;
  conversions: number;
  cvr_pct: number | null;
  recent_cvr_pct: number | null;
  baseline_cvr_pct: number | null;
  revenue: string;
  payout: string;
  anomaly_count: number;
  top_anomaly: string | null;
}

export interface CampaignAnomaly {
  code: string;
  metric: string;
  severity: string;
  title: string;
  description: string;
  baseline: number | null;
  observed: number | null;
  change_pct: number | null;
  first_observed?: string | null;
  explanations: string[];
  next_steps: string[];
}

export interface CampaignHealth {
  campaign_id: string;
  name: string;
  advertiser_id: string;
  advertiser_name: string;
  payout_model: string;
  status: CampaignRow["status"];
  health_score: number | null;
  totals: Record<string, any>;
  recent: Record<string, any>;
  baseline: Record<string, any>;
  anomalies: CampaignAnomaly[];
  daily: Record<string, any>[];
  window: Record<string, any>;
  assigned_publishers: string[];
}

export interface ValidationFinding {
  level: "error" | "warning" | "info";
  code: string;
  field?: string | null;
  parameter?: string | null;
  message: string;
  suggestion?: string | null;
}

export interface PostbackValidation {
  valid: boolean;
  score: number;
  url_masked: string;
  scheme: string | null;
  host: string | null;
  path: string | null;
  profile_id: number | null;
  profile_name: string | null;
  parameters: { name: string; value_masked: string; is_macro: boolean; macro_name?: string | null; is_secret: boolean; mapped_field?: string | null }[];
  findings: ValidationFinding[];
  missing_required: string[];
  suggested_url: string | null;
  summary: string;
  note: string;
  observed?: {
    advertiser_id: string;
    postbacks_analyzed: number;
    recent_postbacks?: number;
    window_start?: string;
    note?: string;
    params: { param: string; in_template: boolean; recent_share_pct: number | null; earlier_share_pct: number | null }[];
  } | null;
}

export interface MacroField {
  param: string;
  macro: string;
  required: boolean;
  kind: "macro" | "secret" | "literal";
}

export interface PostbackProfile {
  id: number;
  name: string;
  integration_type: "advertiser" | "publisher";
  description: string;
  macro_open: string;
  macro_close: string;
  require_https: boolean;
  fields: Record<string, MacroField>;
  is_example: boolean;
  updated_at?: string | null;
}

export interface TrafficSignal {
  code: string;
  title: string;
  detail: string;
  value?: number | null;
  threshold?: number | null;
  evidence: Record<string, unknown>;
}

export interface TrafficSegment {
  publisher_id: string;
  publisher_name: string;
  campaign_id: string;
  campaign_name: string;
  clicks: number;
  conversions: number;
  cvr_pct: number | null;
  classification: "Normal" | "Unusual" | "Requires investigation" | "High-risk pattern" | "Insufficient data";
  signals: TrafficSignal[];
  explanation: string;
}

export interface TrafficReport {
  filters: Record<string, unknown>;
  totals: Record<string, number>;
  segments: TrafficSegment[];
  daily_clicks: { day: string; clicks: number; flagged_clicks: number }[];
  hourly_clicks_peak_day: { hour: string; clicks: number; day: string }[];
  countries: { country: string; clicks: number; share_pct: number }[];
  user_agents: { family: string; clicks: number; share_pct: number }[];
  ip_subnets: { subnet: string; clicks: number; share_pct: number }[];
  classification_counts: Record<string, number>;
}

export interface ReconItem {
  transaction_id: string;
  category: string;
  label: string;
  kind: "discrepancy" | "finding";
  advertiser?: Record<string, unknown> | null;
  platform?: Record<string, unknown> | null;
  detail: string;
}

export interface ReconRun {
  id: string;
  source: string;
  advertiser_filename: string | null;
  platform_filename: string | null;
  created_at: string;
  summary: {
    advertiser_rows: number;
    advertiser_unique_transactions: number;
    platform_rows: number;
    platform_unique_transactions: number;
    platform_approved_rows: number;
    matched_approved: number;
    discrepancy: number;
    discrepancy_pct: number;
    breakdown: { key: string; label: string; count: number }[];
    findings: { key: string; label: string; count: number }[];
    revenue_difference_total: string;
    payout_difference_total: string;
    advertiser_revenue_total: string;
    platform_revenue_total: string;
    note: string;
  };
  items: ReconItem[];
  investigation?: Investigation;
}

export interface QASuite {
  key: string;
  name: string;
  path: string;
  kind: string;
  description: string;
  target: string;
}

export interface QAExecution {
  id: number;
  run_id: string;
  suite: string;
  suite_name: string;
  test_name: string;
  status: "running" | "passed" | "failed" | "error" | "skipped";
  duration_ms: number | null;
  classification: string | null;
  error_message: string | null;
  stack_trace: string | null;
  explanation: { summary: string; classification: string; likely_cause: string; next_steps: string[]; source: string } | null;
  artifacts: Record<string, any>;
  started_at: string;
  finished_at: string | null;
}
