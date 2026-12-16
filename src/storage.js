/**
 * Where uploaded scripts live: Supabase Storage, over its REST API.
 *
 * No SDK. Two calls are needed - put one object, get one object - and both
 * are a `fetch` with a bearer header, so a dependency here would be a
 * megabyte of code to save six lines.
 *
 * The file a teacher uploaded is written once and never modified, so a mark
 * can always be checked against what was actually submitted.
 */
import { config, storageConfigured } from "./config.js";
import { AppError } from "./errors.js";

const base = () => `${config.supabaseUrl}/storage/v1/object`;
const headers = () => ({ Authorization: `Bearer ${config.supabaseKey}` });

function assertConfigured() {
  if (!storageConfigured()) {
    throw new AppError(
      503,
      "STORAGE_NOT_CONFIGURED",
      "File storage is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.",
    );
  }
}

export async function put(key, bytes, contentType) {
  assertConfigured();
  const response = await fetch(`${base()}/${config.bucket}/${key}`, {
    method: "POST",
    headers: { ...headers(), "Content-Type": contentType, "x-upsert": "true" },
    body: bytes,
  });
  if (!response.ok) {
    throw new AppError(502, "STORAGE_WRITE_FAILED", `Could not store the upload: ${await response.text()}`);
  }
  return key;
}

export async function get(key) {
  assertConfigured();
  const response = await fetch(`${base()}/${config.bucket}/${key}`, { headers: headers() });
  if (!response.ok) {
    throw new AppError(502, "STORAGE_READ_FAILED", `Could not read the stored file (${response.status}).`);
  }
  return Buffer.from(await response.arrayBuffer());
}
