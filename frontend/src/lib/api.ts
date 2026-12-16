/**
 * The single place the browser talks to the API.
 *
 * Three things it guarantees, because getting them wrong is how a UI starts
 * lying to the user:
 *
 *  - Every error comes back as a typed `ApiError` carrying the backend's
 *    machine-readable `code`. Screens branch on the code (AI_NOT_CONFIGURED,
 *    RESULTS_NOT_PUBLISHED, DUPLICATE_SUBMISSION) rather than on prose.
 *  - Authenticated binary fetches (scan images, PDFs) go through the same
 *    token handling as JSON, because an <img src> cannot send a bearer header.
 *  - A 401 clears the session once, centrally, instead of each screen
 *    inventing its own redirect.
 */
import type {
  Calibration, CollegeContext, CurrentUser, Page, QuickResult, RunProgress,
  RunSummary,
} from "./types";

/**
 * Where the API lives.
 *
 * Resolved at RUNTIME, not at build. `NEXT_PUBLIC_*` values are compiled
 * into the browser bundle, so an image built once cannot be pointed at a
 * different API later - which is exactly what deploying the same image to
 * staging and production requires. The server injects `window.__API_BASE__`
 * per request from its own environment (see app/layout.tsx); the build-time
 * value is only a fallback for local development.
 */
declare global {
  interface Window {
    __API_BASE__?: string;
  }
}

export const API_BASE =
  (typeof window !== "undefined" && window.__API_BASE__) ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "http://127.0.0.1:8000/api/v1";

const TOKEN_KEY = "exameval.token";

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** True when the cause is missing configuration rather than user error. */
  get isNotConfigured() {
    return (
      this.code === "AI_NOT_CONFIGURED" ||
      this.code === "OCR_NOT_CONFIGURED" ||
      this.code === "NOT_CONFIGURED"
    );
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

async function toApiError(response: Response): Promise<ApiError> {
  let code = `HTTP_${response.status}`;
  let message = response.statusText || "Request failed";
  let details: Record<string, unknown> = {};
  try {
    const body = await response.json();
    if (body?.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      details = body.error.details ?? {};
    }
  } catch {
    // A non-JSON error body (a proxy page, a crash) must not mask the status.
  }
  return new ApiError(response.status, code, message, details);
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, formData, signal } = options;
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: formData ?? (body !== undefined ? JSON.stringify(body) : undefined),
      signal,
    });
  } catch (cause) {
    // A network failure is not a server error; say so plainly so the user
    // checks whether the backend is running rather than hunting a bug.
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      `Cannot reach the API at ${API_BASE}. Is the backend running?`,
      { cause: String(cause) },
    );
  }

  if (response.status === 401) {
    setToken(null);
    onUnauthorized?.();
    throw await toApiError(response);
  }
  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) return undefined as T;
  return (await response.json()) as T;
}

/** Fetch a protected binary resource as an object URL the browser can render. */
export async function fetchBlobUrl(path: string): Promise<string> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${API_BASE}${path}`, { headers });
  if (!response.ok) throw await toApiError(response);
  return URL.createObjectURL(await response.blob());
}

/** Download a protected file, preserving the server's filename. */
export async function download(path: string, fallbackName: string) {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${API_BASE}${path}`, { headers });
  if (!response.ok) throw await toApiError(response);

  const disposition = response.headers.get("content-disposition") ?? "";
  const match = /filename="?([^"]+)"?/.exec(disposition);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = match?.[1] ?? fallbackName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: CurrentUser;
  permissions: Record<string, boolean>;
}

interface MeResponse {
  user: CurrentUser;
  college: CollegeContext | null;
  permissions: Record<string, boolean>;
}

export const api = {
  // ------------------------------------------------------------- session
  login: (email: string, password: string) =>
    request<LoginResponse>("/auth/login", {
      method: "POST",
      body: { email, password },
    }),

  me: () => request<MeResponse>("/auth/me"),

  // --------------------------------------------------------------- work
  /**
   * Hand over the upload and get a run to drive. Makes no model calls, so
   * it returns at once however long the document is.
   */
  start: (input: {
    answerSheet: File;
    questionPaper?: File | null;
    combined: boolean;
    title?: string;
    signal?: AbortSignal;
  }) => {
    const form = new FormData();
    form.append("answer_sheet", input.answerSheet);
    if (!input.combined && input.questionPaper) {
      form.append("question_paper", input.questionPaper);
    }
    form.append("combined", String(input.combined));
    if (input.title) form.append("title", input.title);
    return request<RunProgress>("/quick/start", {
      method: "POST",
      formData: form,
      signal: input.signal,
    });
  },

  /**
   * Advance a run by one unit of work: one batch of pages, or one question.
   *
   * Kept small on purpose. A 58-page booklet is half an hour of model time;
   * as one request it would hold a connection open with nothing to show and
   * lose everything to a timeout. One step at a time means real progress and
   * a run that survives.
   */
  step: (examinationId: string, signal?: AbortSignal) =>
    request<RunProgress>(`/quick/runs/${examinationId}/step`, {
      method: "POST",
      signal,
    }),

  /** What the system has learned from corrections so far. */
  calibration: () => request<Calibration>("/quick/calibration"),

  runs: (page = 1, pageSize = 20) =>
    request<Page<RunSummary>>(
      `/quick/runs?page=${page}&page_size=${pageSize}`,
    ),

  run: (examinationId: string) =>
    request<QuickResult>(`/quick/runs/${examinationId}`),

  /** Change one mark. Writes a new record; the model's stays on file. */
  amendMark: (answerId: string, awardedMarks: number, feedback?: string) =>
    request<QuickResult>(`/quick/answers/${answerId}/mark`, {
      method: "PATCH",
      body: { awarded_marks: awardedMarks, feedback },
    }),

  /** The gate. Nothing is final until this is pressed. */
  approve: (examinationId: string) =>
    request<QuickResult>(`/quick/runs/${examinationId}/approve`, {
      method: "POST",
    }),
};
