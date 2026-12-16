/**
 * The single place the browser talks to the API.
 *
 * Two things it guarantees, because getting them wrong is how a UI starts
 * lying to the person using it: every failure arrives as an ApiError carrying
 * the server's machine-readable `code`, so screens branch on the code rather
 * than on prose; and a 401 clears the session once, centrally, instead of
 * each screen inventing its own redirect.
 */
const BASE = "/api";
const TOKEN_KEY = "evalu.token";

export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** True when the cause is missing configuration rather than user error. */
  get isNotConfigured() {
    return this.code === "AI_NOT_CONFIGURED" || this.code === "STORAGE_NOT_CONFIGURED";
  }
}

export const token = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (value) => (value ? localStorage.setItem(TOKEN_KEY, value) : localStorage.removeItem(TOKEN_KEY)),
};

let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => (onUnauthorized = fn);

async function request(path, { method = "GET", body, form, signal } = {}) {
  const headers = {};
  const current = token.get();
  if (current) headers.Authorization = `Bearer ${current}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
      signal,
    });
  } catch (cause) {
    if (cause.name === "AbortError") throw cause;
    // A network failure is not a server error. Say which it is, so the
    // person checks their connection rather than hunting a bug.
    throw new ApiError(0, "NETWORK_ERROR", "Cannot reach the server. Check your connection.");
  }

  if (response.status === 401) {
    token.set(null);
    onUnauthorized();
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      body?.error?.code ?? `HTTP_${response.status}`,
      body?.error?.message ?? response.statusText,
      body?.error?.details ?? {},
    );
  }
  return response.status === 204 ? null : response.json();
}

export const api = {
  login: (email, password) => request("/auth/login", { method: "POST", body: { email, password } }),

  /** Make an account. Comes back signed in, like login. */
  register: (fullName, email, password) =>
    request("/auth/register", {
      method: "POST",
      body: { full_name: fullName, email, password },
    }),

  /** Hand the server the Supabase token from the Google round trip. It is the
   *  only party that can confirm whose it is. */
  google: (accessToken) => request("/auth/google", { method: "POST", body: { access_token: accessToken } }),

  me: () => request("/auth/me"),

  /** What this deployment can do: used to decide whether to offer Google. */
  health: () => request("/health"),

  /** Hand over the upload and get a run to drive. Makes no model calls, so it
   *  returns at once however long the document is. */
  start: ({ answerSheet, questionPaper, combined, title, signal }) => {
    const form = new FormData();
    form.append("answer_sheet", answerSheet);
    if (!combined && questionPaper) form.append("question_paper", questionPaper);
    form.append("combined", String(combined));
    if (title) form.append("title", title);
    return request("/runs", { method: "POST", form, signal });
  },

  /** Advance a run by one unit: one batch of pages, or one question. */
  step: (id, signal) => request(`/runs/${id}/step`, { method: "POST", signal }),

  runs: (page = 1) => request(`/runs?page=${page}`),
  run: (id) => request(`/runs/${id}`),

  /** Change one mark. Writes a new record; the model's stays on file. */
  amend: (questionId, marks, feedback) =>
    request(`/questions/${questionId}/mark`, {
      method: "PATCH",
      body: { awarded_marks: marks, feedback },
    }),

  /** The gate. Nothing is final until this is pressed. */
  approve: (id) => request(`/runs/${id}/approve`, { method: "POST" }),

  calibration: () => request("/calibration"),
};
