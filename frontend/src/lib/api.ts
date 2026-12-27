import type { ClientRoot } from "@/lib/clients";
import type { SourceKey } from "@/lib/sources";

export interface ProjectUsage {
  total_tokens: number;
  cost: number;
  messages: number;
  session_count: number;
  by_source: string[];
}

export interface SessionDetailEntry {
  session_id: string;
  tokens: number;
  cost: number;
  title: string | null;
  first_ts: string | number | null;
  last_ts: string | number | null;
  cwd: string | null;
  date: string | null;
}

export interface SourceProjectUsage {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  total_tokens: number;
  cost: number;
  cost_incomplete?: boolean;
  messages: number;
  session_count: number;
  by_day: Record<string, { tokens: number; cost: number }>;
  sessions_detail: SessionDetailEntry[];
}

export interface OpenRouterUsage {
  unavailable: boolean;
  reason?: string;
  models?: Record<string, { tokens: number; cost: number; requests: number }>;
  by_day?: Record<string, { tokens: number; cost: number }>;
}

export interface UsageSnapshot {
  sources: {
    claude_code: Record<string, SourceProjectUsage>;
    codex: Record<string, SourceProjectUsage>;
    opencode: Record<string, SourceProjectUsage>;
    hermes: Record<string, SourceProjectUsage>;
    agy: Record<string, SourceProjectUsage>;
    openrouter: OpenRouterUsage;
  };
  combined: Record<string, ProjectUsage>;
}

export interface RoiSettings {
  subscription_cost_claude: number | null;
  subscription_cost_codex: number | null;
  hourly_rate: number | null;
  subscription_start_claude: string | null;
  subscription_start_codex: string | null;
}

export interface DailyProjectRow {
  date: string;
  source: string;
  project: string;
  tokens: number;
  cost: number | null;
}

export interface DailyModelRow {
  date: string;
  model: string;
  tokens: number;
  cost: number;
}

export interface HistoryResponse {
  daily_project: DailyProjectRow[];
  daily_model: DailyModelRow[];
}

/** Error HTTP con el status, para que la UI distinga un 400 (parámetro inválido) de una caída. */
export class HttpError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "HttpError";
    this.status = status;
  }
}

/** Tiempo máximo de espera por petición. Sin él, un servidor colgado deja la UI en blanco. */
const REQUEST_TIMEOUT_MS = 15_000;

/** fetch + JSON que falla con un Error legible si el servidor responde != 2xx
 * (sin esto un 500 llega como JSON de error y se trata como datos válidos).
 * Aborta tras REQUEST_TIMEOUT_MS y lo reporta como error legible. */
async function getJson<T>(input: string, init?: RequestInit): Promise<T> {
  const label = `${init?.method ?? "GET"} ${input}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    let res: Response;
    try {
      res = await fetch(input, { ...init, signal: controller.signal });
    } catch {
      throw new Error(`${label} → sin respuesta del servidor (timeout o red)`);
    }
    if (!res.ok) {
      let detail = "";
      try {
        const body = (await res.json()) as { error?: string };
        if (body?.error) detail = `: ${body.error}`;
      } catch {
        // cuerpo no JSON: basta con el status
      }
      throw new HttpError(`${label} → HTTP ${res.status}${detail}`, res.status);
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

/** Qué opción sale más barata para el mismo consumo (usado por roi.ts y el briefing). */
export type CostWinner = "subscription" | "api" | "tie";

export type Coverage = "full" | "partial" | "none";

export interface MonthCoverage {
  month: string;
  coverage: Exclude<Coverage, "none">;
  since: string | null;
}

export interface BriefingKpi {
  current: number;
  previous: number | null;
  delta_pct: number | null;
}

export interface BriefingSignal {
  id: string;
  severity: "warning" | "info";
  title: string;
  evidence: string[];
  link: string;
}

export interface BriefingSubscription {
  configured: boolean;
  paid: number | null;
  api_equivalent: number | null;
  winner: CostWinner | null;
  savings: number | null;
}

export interface Account {
  id: string;
  provider: "claude_code";
  label: string;
  location: string;
  default: boolean;
  monthly_cost: number | null;
  start_date: string | null;
}

export interface BriefingAccount extends BriefingSubscription {
  id: string;
  label: string;
  source: string;
}

export interface BriefingProject {
  project: string;
  client: string;
  cost: number;
  share: number;
}

export interface BriefingResponse {
  source: SourceKey;
  window: { month: string; from: string; to: string };
  compare: { month: string; from: string; to: string; coverage: Coverage; since: string | null };
  eligible_months: MonthCoverage[];
  kpis: {
    cost: BriefingKpi;
    tokens: BriefingKpi;
    active_days: { current: number; previous: number | null };
    cost_incomplete: boolean;
  };
  subscription: BriefingSubscription;
  accounts?: BriefingAccount[];
  top_projects: BriefingProject[];
  attention: BriefingSignal[];
  degraded: boolean;
}

export function fetchBriefing(source: SourceKey, compare: string | null): Promise<BriefingResponse> {
  const params = new URLSearchParams({ source });
  if (compare) params.set("compare", compare);
  return getJson(`/api/briefing?${params}`);
}

export function fetchHistory(days: number): Promise<HistoryResponse> {
  return getJson(`/api/history?days=${days}`);
}

export function fetchRoiSettings(): Promise<RoiSettings> {
  return getJson("/api/roi-settings");
}

export function saveRoiSettings(settings: Partial<RoiSettings>): Promise<RoiSettings> {
  return getJson("/api/roi-settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
}

export interface AppSettings {
  client_roots: ClientRoot[];
  accounts: Account[];
  onboarding_completed_at: string | null;
  degraded: boolean;
}

export function fetchAppSettings(): Promise<AppSettings> {
  return getJson("/api/app-settings");
}

export function saveAppSettings(settings: { client_roots: ClientRoot[]; accounts?: Account[] }): Promise<AppSettings> {
  return getJson("/api/app-settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
}

export function completeOnboarding(): Promise<{ onboarding_completed_at: string }> {
  return getJson("/api/app-settings/onboarding", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
}

/** Mensaje del servidor en un 400 ("… → HTTP 400: <mensaje>"); null en cualquier otro caso. */
export function errorDetail(err: unknown): string | null {
  if (!(err instanceof HttpError) || err.status !== 400) return null;
  const detail = err.message.split(": ").slice(1).join(": ");
  return detail || null;
}

export type RecommendationKind = "skill" | "plugin" | "prompt" | "costo";
export type RecommendationImpact = "alto" | "medio" | "bajo";
export type RecommendationStatus = "nueva" | "aplicada" | "saltada" | "resuelta";
export type UserStatus = Exclude<RecommendationStatus, "resuelta">;

export interface PatternEvidence {
  sessions: number;
  days: number;
  tokens: number;
  projects: string[];
  sources: string[];
  snippets: string[];
}

export interface CostEvidence {
  rule: string;
  items: string[];
  link: string;
  projects: string[];
  sources: string[];
}

export interface Recommendation {
  id: string;
  first_seen: string;
  last_seen: string;
  tool: string;
  tokens: number;
  pattern: string;
  kind: RecommendationKind;
  description: string;
  impact: RecommendationImpact;
  evidence: PatternEvidence | CostEvidence;
  draft: string;
  status: RecommendationStatus;
  status_at: string | null;
  generator: string;
}

export interface RecommendationRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  trigger: "diario" | "manual";
  backend: EngineBackend;
  model: string | null;
  attempts: number;
  status: "corriendo" | "ok" | "degraded" | "error";
  prompts: number | null;
  clusters: number | null;
  created: number | null;
  updated: number | null;
  resolved: number | null;
  error: string | null;
  llm_tokens: number | null;
  llm_cost: number | null;
}

export interface RecommendationsResponse {
  recommendations: Recommendation[];
  last_run: RecommendationRun | null;
  running: boolean;
  degraded: boolean;
}

export type EngineBackend = "hermes" | "claude" | "none";

export interface EngineSettings {
  backend: EngineBackend;
  llm_chain: string[];
}

export interface AvailableBackends {
  hermes: boolean;
  claude: boolean;
}

export interface EngineSettingsResponse extends EngineSettings {
  available: AvailableBackends;
}

const JSON_POST = { method: "POST", headers: { "Content-Type": "application/json" } } as const;

export function fetchRecommendations(status: RecommendationStatus): Promise<RecommendationsResponse> {
  return getJson(`/api/recommendations?estado=${status}`);
}

export function setRecommendationStatus(id: string, status: UserStatus): Promise<Recommendation> {
  return getJson(`/api/recommendations/${encodeURIComponent(id)}/estado`, { ...JSON_POST, body: JSON.stringify({ status }) });
}

export function runRecommendations(): Promise<{ run_id: number }> {
  return getJson("/api/recommendations/run", { ...JSON_POST, body: "{}" });
}

export function fetchEngineSettings(): Promise<EngineSettingsResponse> {
  return getJson("/api/engine-settings");
}

export function saveEngineSettings(settings: EngineSettings): Promise<EngineSettings> {
  return getJson("/api/engine-settings", { ...JSON_POST, body: JSON.stringify(settings) });
}
