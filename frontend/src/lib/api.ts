import type {
  AuditEvent,
  ScoringPolicy, PolicyVersion, PolicyPreview,
  AuthResponse,
  Bill,
  BillInput,
  BillPatch,
  BillSummary,
  Bol,
  BolInput,
  BulkIngestResult,
  Carrier,
  CarrierInput,
  CompanyInput,
  CompanyProfile,
  Contract,
  ContractInput,
  DisputeOutcome,
  HealthStatus,
  Metrics,
  Page,
  RecordQuery,
  PartnerFirm,
  PartnerInput,
  ReviewDecision,
  Session,
  SessionProfile,
  SignupInput,
  SsoConfig,
  Shipment,
  ShipmentDetail,
  ShipmentInput,
  User,
  UserInput,
  UserPatch,
} from "../types";

export const API_BASE = import.meta.env.VITE_API_BASE || "/api";

/** Fired on window after any successful change, so shared counts (the sidebar) can refresh. */
export const DATA_CHANGED_EVENT = "freightflow:data-changed";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let currentSession: Session | null = null;
let onUnauthorized: (() => void) | null = null;

/**
 * Fired on window with the workspace-wide metrics whenever any page fetches
 * them, so the sidebar's counts follow without a request of their own.
 */
export const METRICS_EVENT = "freightflow:metrics";
export type MetricsEventDetail = { tenantId: string | undefined; metrics: Metrics };

const workspaceMetrics: { tenantId?: string; at: number; pending: Promise<Metrics> | null } = { at: 0, pending: null };

/** Unfiltered metrics; callers that ask at the same time share one request. */
function fetchWorkspaceMetrics(): Promise<Metrics> {
  const tenantId = currentSession?.tenantId;
  if (workspaceMetrics.pending && workspaceMetrics.tenantId === tenantId) return workspaceMetrics.pending;
  const pending: Promise<Metrics> = request<Metrics>("/metrics")
    .then((metrics) => {
      if (currentSession?.tenantId === tenantId) {
        workspaceMetrics.at = Date.now();
        window.dispatchEvent(new CustomEvent<MetricsEventDetail>(METRICS_EVENT, { detail: { tenantId, metrics } }));
      }
      return metrics;
    })
    .finally(() => {
      if (workspaceMetrics.pending === pending) workspaceMetrics.pending = null;
    });
  workspaceMetrics.tenantId = tenantId;
  workspaceMetrics.at = 0;
  workspaceMetrics.pending = pending;
  return pending;
}

/** Milliseconds since this workspace's metrics last arrived (Infinity if never). */
export function workspaceMetricsAge(): number {
  if (workspaceMetrics.tenantId !== currentSession?.tenantId || !workspaceMetrics.at) return Infinity;
  return Date.now() - workspaceMetrics.at;
}

export function configureApi(session: Session | null, unauthorizedHandler: (() => void) | null) {
  currentSession = session;
  onUnauthorized = unauthorizedHandler;
}

type Query = Record<string, string | number | boolean | null | undefined | string[]>;

function buildQuery(query?: Query) {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      if (value.length) params.set(key, value.join(","));
    } else {
      params.set(key, String(value));
    }
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** Turn a FastAPI error body (string detail or validation list) into one readable sentence. */
export function readableError(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (item && typeof item === "object") {
            const loc = Array.isArray((item as { loc?: unknown[] }).loc)
              ? ((item as { loc: unknown[] }).loc.filter((part) => part !== "body").join(" › "))
              : "";
            const msg = (item as { msg?: string }).msg ?? "Invalid value";
            return loc ? `${loc}: ${msg}` : msg;
          }
          return String(item);
        })
        .join("; ");
    }
    if (detail && typeof detail === "object") return JSON.stringify(detail);
  }
  if (typeof body === "string" && body.trim()) return body;
  if (status === 0) return "The API could not be reached.";
  return `Request failed (${status})`;
}

type RequestOptions = Omit<RequestInit, "body"> & {
  query?: Query;
  body?: unknown;
  auth?: boolean;
  tenantId?: string;
  /** Retry once after a network error or 502/503/504. Defaults to true for GET. */
  retry?: boolean;
  timeoutMs?: number;
  /** Return the body as a Blob (file downloads) instead of parsed JSON. */
  responseType?: "json" | "blob";
};

/**
 * A hosted backend on a free plan sleeps when idle and takes about a minute to
 * start. The frontend proxy waits up to 120 s for it, so requests give up just
 * before that, and an idempotent request is retried once if the first attempt
 * hit the proxy while the server was still starting.
 */
const REQUEST_TIMEOUT_MS = 100_000;
const RETRY_DELAY_MS = 2_000;
const RETRYABLE_STATUS = new Set([502, 503, 504]);
const TIMEOUT_MESSAGE = "The server took too long to respond. It may still be starting up; please try again.";
const UNREACHABLE_MESSAGE = "The server could not be reached. Check your connection and try again.";

async function fetchWithTimeout(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (error) {
    throw new ApiError(0, controller.signal.aborted ? TIMEOUT_MESSAGE : UNREACHABLE_MESSAGE);
  } finally {
    window.clearTimeout(timer);
  }
}

async function request<T>(
  path: string,
  { query, body, auth = true, tenantId, headers, retry, timeoutMs = REQUEST_TIMEOUT_MS, responseType = "json", ...init }: RequestOptions = {},
): Promise<T> {
  const finalHeaders: Record<string, string> = { Accept: "application/json", ...(headers as Record<string, string> | undefined) };
  if (body !== undefined) finalHeaders["Content-Type"] = "application/json";
  if (auth && currentSession) {
    finalHeaders.Authorization = `Bearer ${currentSession.token}`;
  }
  const tenant = tenantId ?? currentSession?.tenantId;
  if (tenant) finalHeaders["X-Tenant-ID"] = tenant;

  const method = (init.method ?? "GET").toUpperCase();
  const url = `${API_BASE}${path}${buildQuery(query)}`;
  const requestInit: RequestInit = { ...init, headers: finalHeaders, body: body === undefined ? undefined : JSON.stringify(body) };
  const attempts = (retry ?? method === "GET") ? 2 : 1;

  let response: Response | null = null;
  for (let attempt = 1; ; attempt += 1) {
    try {
      response = await fetchWithTimeout(url, requestInit, timeoutMs);
      if (attempt < attempts && RETRYABLE_STATUS.has(response.status)) {
        await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAY_MS));
        continue;
      }
      break;
    } catch (error) {
      // A timeout already waited the full budget; only quick failures are retried.
      const timedOut = error instanceof ApiError && error.message === TIMEOUT_MESSAGE;
      if (attempt >= attempts || timedOut) throw error;
      await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAY_MS));
    }
  }

  if (response.ok && method !== "GET" && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event(DATA_CHANGED_EVENT));
  }
  if (response.status === 204) return undefined as T;
  if (responseType === "blob" && response.ok) return (await response.blob()) as T;

  const text = await response.text();
  let parsed: unknown = text;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }

  if (!response.ok) {
    if (response.status === 401 && auth && currentSession && onUnauthorized) {
      onUnauthorized();
    }
    throw new ApiError(response.status, readableError(parsed, response.status));
  }
  return parsed as T;
}

export type BillQuery = {
  status?: string[];
  q?: string;
  carrier_id?: string;
  date_from?: string;
  date_to?: string;
  resolved?: boolean;
  sort?: string;
  limit?: number;
  offset?: number;
};

export type MetricsQuery = { date_from?: string; date_to?: string; carrier_id?: string };
export type BulkBillAction = "approve" | "approve_payable" | "dispute" | "reject" | "reaudit" | "delete";
export type BulkResult = {
  action: string;
  succeeded: number;
  failed: number;
  items: Array<{ id: string; ok: boolean; error?: string }>;
};

export const api = {
  scoringPolicy: () => request<{ active: PolicyVersion; defaults: ScoringPolicy }>("/scoring-policy"),
  scoringHistory: () => request<PolicyVersion[]>("/scoring-policy/history"),
  previewScoring: (config: ScoringPolicy) => request<PolicyPreview>("/scoring-policy/preview", { method: "POST", body: config }),
  saveScoring: (config: ScoringPolicy, expected_version: number, reason: string) => request<PolicyVersion>("/scoring-policy", { method: "PUT", body: { config, expected_version, reason } }),
  // Auth
  // Signing in twice only creates a second session, so a transient failure is retried.
  login: (email: string, password: string) =>
    request<AuthResponse>("/auth/login", { method: "POST", auth: false, retry: true, body: { email, password } }),
  signup: (input: SignupInput) => request<AuthResponse>("/auth/signup", { method: "POST", auth: false, body: input }),
  ssoConfig: () => request<SsoConfig>("/auth/oidc/config", { auth: false }),
  ssoExchange: (ticket: string) =>
    request<AuthResponse>("/auth/oidc/exchange", { method: "POST", auth: false, body: { ticket } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  session: () => request<SessionProfile>("/session"),

  // Health
  /** Fire-and-forget request that starts waking a sleeping backend before the visitor signs in. */
  wake: () => request<unknown>("/health", { auth: false, retry: false }).catch(() => undefined),
  healthDb: () => request<HealthStatus>("/health/db", { auth: false }),
  healthGraph: () => request<HealthStatus>("/health/graph", { auth: false }),

  // Metrics
  metrics: (query: MetricsQuery = {}) =>
    query.date_from || query.date_to || query.carrier_id ? request<Metrics>("/metrics", { query }) : fetchWorkspaceMetrics(),

  // Bills
  bills: (query: BillQuery = {}) => request<Page<BillSummary>>("/freight-bills", { query }),
  /** Every bill matching the filters as CSV, streamed by the API (no row limit). */
  exportBills: (query: BillQuery, layout: "invoices" | "payment" | "lines" = "invoices") =>
    request<Blob>("/freight-bills/export.csv", { query: { ...query, layout }, responseType: "blob", headers: { Accept: "text/csv" } }),
  bill: (id: string) => request<Bill>(`/freight-bills/${encodeURIComponent(id)}`),
  audit: (id: string) => request<AuditEvent[]>(`/freight-bills/${encodeURIComponent(id)}/audit`),
  createBill: (bill: BillInput) =>
    request<{ id: string; status: string; message: string }>("/freight-bills", { method: "POST", body: bill }),
  createBills: (bills: BillInput[]) => request<BulkIngestResult>("/freight-bills", { method: "POST", body: bills }),
  updateBill: (id: string, patch: BillPatch) =>
    request<Bill>(`/freight-bills/${encodeURIComponent(id)}`, { method: "PATCH", body: patch }),
  deleteBill: (id: string) => request<void>(`/freight-bills/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reauditBill: (id: string) =>
    request<{ id: string; status: string }>(`/freight-bills/${encodeURIComponent(id)}/reaudit`, { method: "POST" }),
  review: (id: string, decision: ReviewDecision, notes: string) =>
    request<{ id: string; message: string }>(`/review/${encodeURIComponent(id)}`, {
      method: "POST",
      body: { reviewer_decision: decision, reviewer_notes: notes || null },
    }),
  bulkBills: (ids: string[], action: BulkBillAction, notes?: string) =>
    request<BulkResult>("/freight-bills/bulk", { method: "POST", body: { ids, action, notes: notes || null } }),
  resolveDispute: (id: string, outcome: DisputeOutcome, approvedAmount: number | null, notes: string) =>
    request<Bill>(`/freight-bills/${encodeURIComponent(id)}/resolve-dispute`, {
      method: "POST",
      body: { outcome, approved_amount: approvedAmount, notes: notes || null },
    }),

  // Carriers
  carriers: (query: { q?: string; status?: string; limit?: number; offset?: number; date_from?: string; date_to?: string } = {}) =>
    request<Page<Carrier>>("/carriers", { query }),
  createCarrier: (input: CarrierInput) => request<Carrier>("/carriers", { method: "POST", body: input }),
  updateCarrier: (id: string, input: Partial<CarrierInput>) =>
    request<Carrier>(`/carriers/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deleteCarrier: (id: string) => request<void>(`/carriers/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Contracts
  contracts: (query: RecordQuery = {}) =>
    request<Page<Contract>>("/contracts", { query }),
  contract: (id: string) => request<Contract>(`/contracts/${encodeURIComponent(id)}`),
  createContract: (input: ContractInput) => request<Contract>("/contracts", { method: "POST", body: input }),
  updateContract: (id: string, input: Partial<ContractInput>) =>
    request<Contract>(`/contracts/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deleteContract: (id: string) => request<void>(`/contracts/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Shipments and BOLs
  shipments: (query: RecordQuery = {}) =>
    request<Page<Shipment>>("/shipments", { query }),
  shipment: (id: string) => request<ShipmentDetail>(`/shipments/${encodeURIComponent(id)}`),
  createShipment: (input: ShipmentInput) => request<ShipmentDetail>("/shipments", { method: "POST", body: input }),
  updateShipment: (id: string, input: Partial<ShipmentInput>) =>
    request<ShipmentDetail>(`/shipments/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deleteShipment: (id: string) => request<void>(`/shipments/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createBol: (shipmentId: string, input: BolInput) =>
    request<Bol>(`/shipments/${encodeURIComponent(shipmentId)}/bols`, { method: "POST", body: input }),
  updateBol: (id: string, input: Partial<BolInput>) =>
    request<Bol>(`/bols/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deleteBol: (id: string) => request<void>(`/bols/${encodeURIComponent(id)}`, { method: "DELETE" }),

  bulkRecords: (kind: "carriers" | "contracts" | "shipments", ids: string[], action: "delete" | "set_status", status?: string) =>
    request<BulkResult>(`/${kind}/bulk`, { method: "POST", body: { ids, action, status: status ?? null } }),

  // Company and partners
  company: () => request<CompanyProfile | null>("/company"),
  saveCompany: (input: CompanyInput) => request<CompanyProfile>("/company", { method: "PUT", body: input }),
  partners: () => request<PartnerFirm[]>("/partner-firms"),
  createPartner: (input: PartnerInput) => request<PartnerFirm>("/partner-firms", { method: "POST", body: input }),
  updatePartner: (id: string, input: Partial<PartnerInput>) =>
    request<PartnerFirm>(`/partner-firms/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deletePartner: (id: string) => request<void>(`/partner-firms/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Team
  users: () => request<User[]>("/users"),
  createUser: (input: UserInput) => request<User>("/users", { method: "POST", body: input }),
  updateUser: (id: string, input: UserPatch) =>
    request<User>(`/users/${encodeURIComponent(id)}`, { method: "PATCH", body: input }),
  deleteUser: (id: string) => request<void>(`/users/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Workspace data tools
  rebuildGraph: () => request<{ status: string; message: string }>("/admin/rebuild-graph", { method: "POST" }),
  loadDemo: () => request<{ status: string; message: string }>("/admin/demo/load", { method: "POST" }),
  deleteDemo: () => request<{ status: string; message: string }>("/admin/demo", { method: "DELETE" }),
  deleteAllData: () =>
    request<{ status: string; message: string }>("/admin/data", { method: "DELETE", query: { confirm: "DELETE_ALL" } }),
};

/** Fetch every page of a paged bill query (used by CSV export). */
