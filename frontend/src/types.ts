export type Role = "admin" | "manager" | "user" | "viewer";

export type User = {
  id: string;
  username: string;
  display_name: string;
  email: string;
  role: Role;
  status: string;
  tenant_id: string;
  created_at?: string | null;
};

export type AuthResponse = {
  token: string;
  expires_at: string;
  user: User;
};

export type Session = {
  token: string;
  expiresAt: string;
  tenantId: string;
  user: User;
};

export type SessionProfile = {
  username: string;
  display_name?: string | null;
  email?: string | null;
  role: Role;
  tenant_id: string;
  company_name?: string | null;
  is_demo: boolean;
};

export type RecordQuery = {
  q?: string;
  carrier_id?: string;
  status?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
};

export type Page<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};

export type BillStatus =
  | "pending"
  | "processing"
  | "awaiting_review"
  | "approved"
  | "disputed"
  | "rejected"
  | "failed";

export type Severity = "ok" | "warn" | "error";

export type Issue = {
  code: string;
  severity: Severity | string;
  message: string;
  detail?: Record<string, unknown>;
  /** The line it is about, on a bill with several. */
  line?: number;
};

export type BillSummary = {
  id: string;
  carrier_id: string | null;
  carrier_name: string;
  bill_number: string;
  bill_date: string | null;
  shipment_reference: string | null;
  lane: string | null;
  billed_weight_kg: number | null;
  line_count: number;
  total_amount: number;
  /** What the audit supports paying; null before an audit. */
  payable_amount: number | null;
  approved_amount: number | null;
  resolution: string | null;
  status: BillStatus;
  decision: string | null;
  confidence_score: number | null;
  risk_score?: number | null;
  issues: Issue[];
  issue_count: number;
  reviewed_by: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type RateRow = {
  lane: string;
  description?: string | null;
  unit?: "kg" | "FTL" | null;
  rate_per_kg?: number | null;
  rate_per_unit?: number | null;
  unit_capacity_kg?: number | null;
  alternate_rate_per_kg?: number | null;
  min_charge?: number | null;
  min_weight_kg?: number | null;
  max_weight_kg?: number | null;
  fuel_surcharge_percent: number;
  revised_on?: string | null;
  revised_fuel_surcharge_percent?: number | null;
  gst_percent?: number | null;
};

export type ExtraService = "pickup" | "delivery" | "loading" | "unloading" | "docket" | "detention" | "toll" | "insurance";

/** One extra line on a bill, before GST. */
export type ExtraCharge = { type: ExtraService | "other"; amount: number };

/** The most a contract allows per shipment for one extra. */
export type AgreedCharge = { type: ExtraService; amount: number; always?: boolean };

/** Every rupee of a charge, a line or a bill is in exactly one of these. */
export type Amounts = { payable: number; disputed: number; held: number; unverified: number };

export type SettledCharge = Amounts & { type: string; billed: number; reason: string | null; missing: string | null };

export type Settlement = Amounts & { charges: SettledCharge[]; lines_payable: number };

export type LineOutcome = "pay" | "pay_agreed" | "hold" | "cannot_verify";

/** One lorry receipt as billed, before GST. */
export type BillLineInput = {
  lr_number?: string | null;
  vehicle_number?: string | null;
  shipment_reference?: string | null;
  lane: string;
  billed_weight_kg: number;
  rate_per_kg?: number | null;
  billing_unit?: string;
  base_charge: number;
  fuel_surcharge: number;
  extra_charges?: ExtraCharge[];
};

export type BillLine = {
  line_number: number;
  lr_number: string | null;
  vehicle_number: string | null;
  shipment_reference: string | null;
  lane: string | null;
  billed_weight_kg: number | null;
  rate_per_kg: number | null;
  billing_unit: string | null;
  base_charge: number | null;
  fuel_surcharge: number | null;
  extra_charges: ExtraCharge[];
  contract_id: string | null;
  outcome: LineOutcome | null;
  payable_amount: number | null;
  disputed_amount: number | null;
  held_amount: number | null;
  unverified_amount: number | null;
  charges: SettledCharge[];
};

/** Why one line of a long bill was settled as it was. */
export type LineEvidence = {
  line: number;
  contract: { id: string; matched_rate_row?: RateRow | null } | null;
  ambiguity_note: string | null;
  shipment: { id: string; shipment_date?: string; status?: string; total_weight_kg?: number | null } | null;
  bols_count: number;
  delivered_weight_kg: number;
  prior_billed_weight: number;
  prior_bill_ids: string[];
};

export type BillEvidence = {
  settlement?: Settlement | null;
  lines?: LineEvidence[];
  scoring_policy?: PolicyVersion | null;
  risk_assessment?: RiskAssessment | null;
  findings?: Issue[];
  chosen_contract?: (Partial<Contract> & { id?: string; matched_rate_row?: RateRow | null }) | null;
  ambiguity_note?: string | null;
  shipment?: Record<string, unknown> | null;
  bols?: Array<Record<string, unknown>>;
  bols_count?: number;
  prior_billed_weight?: number;
  prior_bill_ids?: string[];
  graph_anomalies?: Issue[];
  agent_error?: string | null;
  payload_extra_fields?: Record<string, unknown>;
  [key: string]: unknown;
};

export type Bill = BillSummary & {
  workflow_type: string;
  idempotency_key: string | null;
  lines: BillLine[];
  rate_per_kg: number | null;
  billing_unit: string | null;
  base_charge: number | null;
  fuel_surcharge: number | null;
  extra_charges?: ExtraCharge[];
  gst_amount: number | null;
  decision_reason: string | null;
  evidence: BillEvidence | null;
  reviewer_decision: string | null;
  reviewer_notes: string | null;
  reviewed_at: string | null;
  resolution_notes: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  processing_started_at: string | null;
  processing_completed_at: string | null;
  correlation_id: string | null;
};

export type BillInput = Partial<BillLineInput> & {
  id?: string;
  idempotency_key?: string;
  carrier_id?: string | null;
  carrier_name: string;
  bill_number: string;
  bill_date: string;
  /** A bill with one lorry receipt has its fields here; one with more has them in `lines`. */
  lines?: BillLineInput[];
  gst_amount: number;
  total_amount: number;
};

export type BillPatch = Partial<Omit<BillInput, "id" | "idempotency_key">>;

export type IngestItemResult = {
  id: string;
  accepted: boolean;
  status: string;
  message?: string;
  error?: string;
};

export type BulkIngestResult = {
  total: number;
  accepted: number;
  rejected: number;
  items: IngestItemResult[];
};

export type AuditEvent = {
  event: string;
  detail: Record<string, unknown> | null;
  actor: string | null;
  created_at: string;
};

export type ReviewDecision = "approve" | "approve_payable" | "dispute" | "reject";
export type DisputeOutcome = "credit_note" | "withdrawn" | "upheld";

export type Carrier = {
  id: string;
  name: string;
  carrier_code: string;
  gstin: string | null;
  bank_account: string | null;
  status: string;
  onboarded_on: string | null;
  contract_count: number;
  shipment_count: number;
  bill_count: number;
  open_exceptions: number;
};

export type CarrierInput = {
  name: string;
  carrier_code: string;
  gstin?: string | null;
  bank_account?: string | null;
  status?: string;
  onboarded_on?: string | null;
};

export type Contract = {
  id: string;
  carrier_id: string;
  carrier_name: string;
  effective_date: string;
  expiry_date: string;
  status: string;
  notes: string | null;
  rate_card: RateRow[];
  extra_charges?: AgreedCharge[];
  volumetric_divisor?: number | null;
  is_active_today: boolean;
};

export type ContractInput = {
  id?: string;
  carrier_id: string;
  effective_date: string;
  expiry_date: string;
  status: string;
  notes?: string | null;
  rate_card: RateRow[];
  extra_charges?: AgreedCharge[];
  volumetric_divisor?: number | null;
};

export type Bol = {
  id: string;
  shipment_id?: string;
  delivery_date: string | null;
  actual_weight_kg: number | null;
  notes: string | null;
};

export type BolInput = {
  id?: string;
  delivery_date: string;
  actual_weight_kg: number;
  notes?: string | null;
};

export type Shipment = {
  id: string;
  carrier_id: string;
  carrier_name: string;
  contract_id: string | null;
  lane: string;
  shipment_date: string | null;
  status: string | null;
  total_weight_kg: number | null;
  volume_m3?: number | null;
  extra_services?: ExtraService[];
  notes: string | null;
  bol_count: number;
  delivered_weight_kg: number;
  billed_weight_kg: number;
  bill_count: number;
};

export type ShipmentDetail = Shipment & {
  bols: Bol[];
  /** `on_shipment` is the part of the invoice billed for this shipment. */
  bills: Array<BillSummary & { on_shipment: { lines: number; billed_weight_kg: number; amount_before_gst: number } | null }>;
};

export type ShipmentInput = {
  id?: string;
  carrier_id: string;
  contract_id?: string | null;
  lane: string;
  shipment_date: string;
  status?: string;
  total_weight_kg: number;
  volume_m3?: number | null;
  extra_services?: ExtraService[];
  notes?: string | null;
  bols?: BolInput[];
};

export type PartnerFirm = {
  id: string;
  name: string;
  firm_type: string;
  registration_number: string | null;
  gstin: string | null;
  contact_name: string;
  contact_email: string;
  contact_phone: string | null;
  status: string;
};

export type PartnerInput = {
  name: string;
  registration_number?: string | null;
  gstin?: string | null;
  contact_name: string;
  contact_email: string;
  contact_phone?: string | null;
};

export type CompanyProfile = {
  id: string;
  tenant_id: string;
  legal_name: string;
  display_name: string;
  gstin: string | null;
  country: string;
  timezone: string;
  billing_email: string;
  status: string;
  ca_partner_firm: PartnerFirm | null;
  sso_required: boolean;
};

export type SignupInput = {
  company_name: string;
  display_name: string;
  email: string;
  password: string;
};

export type SsoConfig = {
  enabled: boolean;
  provider_name: string;
};

export type CompanyInput = {
  legal_name: string;
  display_name: string;
  gstin?: string | null;
  country?: string;
  timezone?: string;
  billing_email: string;
  ca_partner_firm_id?: string | null;
  sso_required?: boolean;
};

export type UserInput = {
  display_name: string;
  email: string;
  role: Role;
  password: string;
};

export type UserPatch = Partial<{
  display_name: string;
  email: string;
  role: Role;
  status: string;
  password: string;
}>;

export type Metrics = {
  tenant_id: string;
  total_bills: number;
  by_status: Record<string, number>;
  by_decision: Record<string, number>;
  avg_confidence_score: number | null;
  billed_value: number;
  approved_value: number;
  held_value: number;
  /** The part of held_value in dispute with carriers. */
  disputed_value?: number;
  recovered_value: number;
  auto_approval_rate: number | null;
  review_backlog: number;
  oldest_review_age_hours: number | null;
  avg_processing_seconds: number | null;
  top_exceptions: Array<{ code: string; count: number }>;
  carriers: Array<{ carrier_id: string | null; carrier_name: string; bills: number; billed_value: number; held: number }>;
  daily: Array<{ date: string; bills: number; billed_value: number; held: number }>;
  rejected_value?: number;
  monthly: Array<{ month: string; bills: number; billed_value: number; approved_value: number; held: number; recovered_value: number }>;
  lanes: Array<{ lane: string | null; bills: number; billed_value: number; held: number }>;
  filters?: { date_from: string | null; date_to: string | null; carrier_id: string | null };
};

export type HealthStatus = { status: string; [key: string]: unknown };

export type RiskBand = { minimum: number; points: number };
export type ScoringPolicy = {
  error_penalty: number; warning_penalty: number; ambiguity_penalty: number;
  auto_approve_threshold: number; dispute_threshold: number;
  amount_bands: RiskBand[]; percentage_bands: RiskBand[];
  error_points: number; warning_points: number; ambiguity_points: number;
};
export type PolicyVersion = { version: number; config: ScoringPolicy; created_by: string | null; reason: string; created_at: string | null };
export type RiskAssessment = {
  score: number; currency: string; identified_overcharge: number | null; overcharge_percentage: number | null;
  contributions: { factor: string; value: string | number | boolean | null; points: number }[];
};
export type PolicyPreview = {
  sampled: number; evaluated: number; skipped: number; routing_changed: number; risk_changed: number; note: string;
  items: { bill_id: string; bill_number: string; before: string; after: string; confidence: number; before_risk: number | null; after_risk: number }[];
};
