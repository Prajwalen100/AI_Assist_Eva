/**
 * DeepSeek. The only module that knows the wire format, and the only one
 * that sees the credential.
 *
 * Transport is `fetch` against the documented OpenAI-compatible endpoint.
 * DeepSeek publishes no first-party SDK, and pulling in another vendor's
 * client to point it somewhere else is a dependency bought for nothing.
 *
 * Structured output: DeepSeek has JSON mode, not schema-constrained
 * decoding. So the schema goes into the prompt, the reply is parsed here, and
 * it is validated against the caller's schema before any caller sees it. A
 * reply that parses but breaks the contract is retried once with the
 * validation errors quoted back - a far better signal than "try again".
 *
 * Blank replies are documented behaviour: when the output is not recognisable
 * as JSON the API returns whitespace and still reports finish_reason "stop".
 * An empty body is therefore a failure to retry, never an empty evaluation.
 */
import { config, aiConfigured } from "./config.js";
import { AppError } from "./errors.js";
import { check, jsonSchemaOf } from "./schemas.js";

/** Statuses worth retrying: rate limits, capacity, gateway faults. */
const RETRYABLE = new Set([408, 409, 429, 500, 502, 503, 504]);

/** finish_reason values that mean "no usable answer", with the code we keep. */
const TERMINAL = {
  length: ["MAX_TOKENS_TRUNCATED", "The reply hit the token ceiling and was truncated."],
  content_filter: ["CONTENT_FILTERED", "The provider's content filter declined this request."],
  insufficient_system_resource: ["PROVIDER_CAPACITY", "The provider reported insufficient capacity."],
};

export function requireConfigured() {
  if (!aiConfigured()) {
    throw new AppError(
      503,
      "AI_NOT_CONFIGURED",
      "No AI credential is configured, so nothing can be marked automatically. " +
        "Set DEEPSEEK_API_KEY, or transcribe and mark by hand.",
      { required: ["DEEPSEEK_API_KEY"] },
    );
  }
}

/** The schema instruction JSON mode needs: the word "json", and the shape. */
function contract(schema) {
  return (
    "\n\n---\nOUTPUT FORMAT\n" +
    "Reply with a single json object and nothing else: no prose before or after it, no markdown " +
    "code fences, no comments.\nIt must validate against this JSON Schema:\n" +
    `${JSON.stringify(jsonSchemaOf(schema))}\n` +
    "Every required property must be present. Use null for an unknown optional value, not an " +
    "empty string. Numbers must be json numbers, not strings. Write Hindi text as plain UTF-8, " +
    "not as escape sequences."
  );
}

const stripFences = (text) =>
  text.trim().replace(/^```(?:json)?\s*/i, "").replace(/```$/, "").trim();

const imagePart = (bytes, mediaType) => ({
  type: "image_url",
  image_url: { url: `data:${mediaType};base64,${bytes.toString("base64")}` },
});

const textPart = (text) => ({ type: "text", text });

export const part = { text: textPart, image: imagePart };

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Exponential backoff with full jitter, honouring Retry-After. */
function backoff(attempt, retryAfter) {
  if (retryAfter) {
    const seconds = Number(retryAfter);
    if (Number.isFinite(seconds)) return Math.min(seconds, 60) * 1000;
  }
  return Math.random() * Math.min(1000 * 2 ** (attempt - 1), 30_000);
}

/**
 * One structured call: prompt in, validated object out.
 *
 * Returns `{ ok, value, error, usage }` rather than throwing, because a
 * single unmarkable answer must not abandon the other nineteen - the caller
 * records the failure against that question and carries on.
 */
export async function callStructured({
  system,
  content,
  schema,
  maxTokens = config.ai.maxTokens,
}) {
  requireConfigured();

  const parts = Array.isArray(content) ? content : [textPart(content)];
  const hasImage = parts.some((p) => p.type === "image_url");
  const model = hasImage ? config.ai.visionModel : config.ai.model;

  // A text-only message goes as a plain string: the parts form is only needed
  // for images, and the string form keeps prompt caching simple.
  const userContent = parts.length === 1 && parts[0].type === "text" ? parts[0].text : parts;

  let messages = [
    { role: "system", content: system + contract(schema) },
    { role: "user", content: userContent },
  ];

  const usage = { input_tokens: 0, output_tokens: 0, cached_tokens: 0, retries: 0 };
  let lastError = "the request was never made";

  for (let attempt = 1; attempt <= config.ai.retries + 1; attempt += 1) {
    usage.retries = attempt - 1;

    let response;
    try {
      response = await fetch(`${config.ai.baseUrl}/chat/completions`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${config.ai.key}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model,
          messages,
          max_tokens: maxTokens,
          stream: false,
          response_format: { type: "json_object" },
        }),
        signal: AbortSignal.timeout(config.ai.timeoutMs),
      });
    } catch (cause) {
      // A timeout or a dropped connection: worth another attempt.
      lastError = `${cause.name}: ${cause.message}`;
      if (attempt <= config.ai.retries) {
        await sleep(backoff(attempt));
        continue;
      }
      return { ok: false, error: lastError, code: "NETWORK_ERROR", usage };
    }

    if (!response.ok) {
      lastError = `HTTP ${response.status}: ${(await response.text()).slice(0, 300)}`;
      if (RETRYABLE.has(response.status) && attempt <= config.ai.retries) {
        await sleep(backoff(attempt, response.headers.get("retry-after")));
        continue;
      }
      return { ok: false, error: lastError, code: `HTTP_${response.status}`, usage };
    }

    const body = await response.json();
    const choice = body.choices?.[0] ?? {};
    const reported = body.usage ?? {};
    usage.input_tokens += reported.prompt_tokens ?? 0;
    usage.output_tokens += reported.completion_tokens ?? 0;
    usage.cached_tokens += reported.prompt_cache_hit_tokens ?? 0;

    const terminal = TERMINAL[choice.finish_reason];
    if (terminal) return { ok: false, code: terminal[0], error: terminal[1], usage };

    const raw = (choice.message?.content ?? "").trim();
    if (!raw) {
      // Documented: unparseable output comes back as whitespace.
      lastError = "The provider returned an empty body, which it does when the output was not valid JSON.";
      if (attempt <= config.ai.retries) {
        await sleep(backoff(attempt));
        continue;
      }
      return { ok: false, code: "EMPTY_RESPONSE", error: lastError, usage };
    }

    let payload;
    try {
      payload = JSON.parse(stripFences(raw));
    } catch (cause) {
      lastError = `the reply was not valid JSON (${cause.message})`;
      payload = null;
    }

    const { value, errors } = payload ? check(schema, payload) : { value: null, errors: [lastError] };
    if (value) return { ok: true, value, usage };

    lastError = errors.join("; ").slice(0, 1000);
    if (attempt <= config.ai.retries) {
      // Semantic retry: quote the failure back rather than re-asking blindly.
      messages = [
        messages[0],
        messages[1],
        {
          role: "user",
          content:
            "Your previous reply could not be used. Fix exactly these problems and reply again " +
            "with the complete json object only:\n" +
            errors.slice(0, 10).map((error) => `- ${error}`).join("\n"),
        },
      ];
      await sleep(backoff(attempt));
      continue;
    }
    return { ok: false, code: "UNPARSEABLE_RESPONSE", error: lastError, usage };
  }

  return { ok: false, code: "RETRIES_EXHAUSTED", error: lastError, usage };
}
