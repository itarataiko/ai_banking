// The API client: every call carries the user's token; errors come back with the API's own words.

export type Role = "accountant" | "chief_accountant" | "admin";

export interface Me {
  user_id: string;
  employee_id: string;
  role: Role;
  tokens_today: number;
  daily_token_limit: number;
  requests_last_minute: number;
  requests_per_minute: number;
}

export interface Citation {
  doc_id: string;
  version: number;
  sections: string[];
  title: string;
}

export interface AskResponse {
  request_id: string;
  answer: string;
  refused: boolean;
  citations: Citation[];
  as_of: string;
  cost_usd: number;
  latency_ms: number;
}

export interface Clause {
  doc_id: string;
  version: number;
  title: string;
  sections: string[];
  heading: string;
  content: string;
  effective_from: string;
  effective_to: string | null;
}

export interface Finding {
  posting_id: string;
  kind: string;
  rule: string;
  explanation: string;
  source: "agent" | "code";
}

export interface DraftSummary {
  draft_id: string;
  original_posting_id: string;
  status: string;
  reversal: string;
  corrections: string[];
  note: string;
  posted_ids: string[];
}

export interface Run {
  thread_id: string;
  status: "done" | "awaiting_approval";
  request: string;
  as_of: string;
  answer: string;
  findings: Finding[];
  pending: { draft_id: string; draft: DraftSummary } | null;
}

export interface RunListItem {
  thread_id: string;
  started_at: string;
  request: string;
  status: "done" | "awaiting_approval" | "failed" | "running";
}

export interface Entry {
  date: string;
  debit: string;
  credit: string;
  amount: string;
  currency: string;
  operation: string;
  purpose: string;
}

export interface Approval {
  draft_id: string;
  original_posting_id: string;
  note: string;
  created_by: string;
  created_at: string;
  thread_id: string | null;
  original: {
    posting_id: string;
    date: string;
    branch: string;
    document_number: string;
    operation: string;
    debit: string;
    credit: string;
    amount: string;
    currency: string;
    counterparty: string;
    iban: string;
    purpose: string;
    created_by: string;
  } | null;
  reversal: Entry;
  corrections: Entry[];
  self_authored: boolean;
}

export interface Decision {
  draft: DraftSummary;
  run: Run | null;
}

export interface UsageUser {
  user_id: string;
  kind: "user" | "evaluation" | "other";
  role: Role | null;
  calls: number;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  tokens_today: number;
  daily_token_limit: number | null;
  last_at: string | null;
}

export interface Usage {
  days: number;
  since: string;
  users: UsageUser[];
  per_day: { day: string; user_id: string; kind: string; tokens: number; cost_usd: number }[];
  per_purpose: { purpose: string; calls: number; tokens: number; cost_usd: number }[];
  total_cost_usd: number;
}

export interface JournalEntry {
  id: number;
  at: string;
  actor: string;
  role: string;
  action: string;
  subject: string;
  request_id: string | null;
  details: Record<string, unknown>;
  hash: string;
}

export interface Journal {
  entries: JournalEntry[];
  next_before: number | null;
  actions: string[];
}

export interface Verification {
  ok: boolean;
  checked: number;
  broken_at: number | null;
}

export interface Metric {
  metric: string;
  value: number | null;
  threshold: string;
  ok: boolean | null;
}

export interface Report {
  run_id: string;
  kind: string;
  config: Record<string, string>;
  metrics: Metric[];
}

export interface Quality {
  latest: Record<string, Report>;
  reports: Report[];
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    readonly retryAfter: number | null = null,
  ) {
    super(detail);
  }
}

const TOKEN_KEY = "ai_banking.token";

export function savedToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function saveToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // Private windows may refuse storage; the session then lasts until the page reloads.
  }
}

type Fetch = typeof fetch;

export class Api {
  constructor(
    private token: string,
    private base = "/api",
    private fetcher: Fetch = (...args) => fetch(...args),
  ) {}

  private async call<T>(path: string, init: RequestInit = {}): Promise<T> {
    const response = await this.fetcher(`${this.base}${path}`, {
      ...init,
      headers: {
        Authorization: `Bearer ${this.token}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
    if (!response.ok) {
      let detail = response.statusText || `HTTP ${response.status}`;
      try {
        const body = (await response.json()) as { detail?: unknown };
        if (typeof body.detail === "string") detail = body.detail;
        else if (Array.isArray(body.detail)) detail = "Check the fields and try again.";
      } catch {
        // not JSON: keep the status text
      }
      const retry = response.headers.get("Retry-After");
      throw new ApiError(response.status, detail, retry ? Number(retry) : null);
    }
    return (await response.json()) as T;
  }

  private post<T>(path: string, body: unknown): Promise<T> {
    return this.call<T>(path, { method: "POST", body: JSON.stringify(body) });
  }

  me = () => this.call<Me>("/me");
  ask = (question: string, as_of: string) =>
    this.post<AskResponse>("/ask", { question, as_of: as_of || null });
  clause = (c: Citation) =>
    this.call<Clause[]>(
      `/policies/${encodeURIComponent(c.doc_id)}/${c.version}?sections=${encodeURIComponent(
        c.sections.join(","),
      )}`,
    );
  startRun = (request: string, as_of: string) =>
    this.post<Run>("/agent/runs", { request, as_of: as_of || null });
  runs = () => this.call<RunListItem[]>("/agent/runs");
  run = (threadId: string) => this.call<Run>(`/agent/runs/${encodeURIComponent(threadId)}`);
  approvals = () => this.call<Approval[]>("/approvals");
  decide = (draftId: string, approve: boolean, comment: string) =>
    this.post<Decision>(`/approvals/${encodeURIComponent(draftId)}`, { approve, comment });
  usage = (days: number) => this.call<Usage>(`/admin/usage?days=${days}`);
  journal = (q: { before?: number; actor?: string; action?: string }) => {
    const params = new URLSearchParams({ limit: "100" });
    if (q.before) params.set("before", String(q.before));
    if (q.actor) params.set("actor", q.actor);
    if (q.action) params.set("action", q.action);
    return this.call<Journal>(`/admin/audit?${params.toString()}`);
  };
  verify = () => this.call<Verification>("/admin/audit/verify");
  quality = () => this.call<Quality>("/admin/quality");
}

/** A message for an error, written for the person reading it. */
export function explain(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      const wait = error.retryAfter;
      const when = wait && wait > 120 ? ` Try again in about ${Math.ceil(wait / 3600)} h.` : "";
      return `${error.detail}.${when}`.replace("..", ".");
    }
    if (error.status === 401) return "Your session has ended. Sign in again.";
    if (error.status === 403) return `Not allowed for your role: ${error.detail}.`;
    return error.detail;
  }
  return "The assistant could not be reached. Check that the API is running and try again.";
}
