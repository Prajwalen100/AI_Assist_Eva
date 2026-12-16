/**
 * Read .env, if there is one, before anything asks for a setting.
 *
 * Node can do this itself with `--env-file`, but only from a command line we
 * control. Shared hosting does not give us one: cPanel and Phusion Passenger
 * start the application for us, from a startup file, with no flags. So the
 * file is read here instead, and `npm start` is the same command everywhere.
 *
 * A variable already present in the environment always wins. The panel's own
 * variables are the ones the host is sure about, and a stale .env left in the
 * directory must never quietly override what the operator just set.
 *
 * No dependency: this is thirty lines, and dotenv is a supply chain.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const FILE = fileURLToPath(new URL("../.env", import.meta.url));

function parse(text) {
  const values = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;

    const split = line.indexOf("=");
    if (split < 1) continue;

    const key = line.slice(0, split).trim().replace(/^export\s+/, "");
    let value = line.slice(split + 1).trim();

    // Quoted values keep their spaces; only a double-quoted one takes escapes,
    // which is how every other .env reader behaves.
    if (value.length > 1 && value[0] === value.at(-1) && (value[0] === '"' || value[0] === "'")) {
      const quote = value[0];
      value = value.slice(1, -1);
      if (quote === '"') value = value.replace(/\\n/g, "\n").replace(/\\"/g, '"');
    }
    values[key] = value;
  }
  return values;
}

export function loadEnv() {
  let text;
  try {
    text = readFileSync(FILE, "utf8");
  } catch {
    return; // No file is normal: the host supplies the variables directly.
  }
  for (const [key, value] of Object.entries(parse(text))) {
    if (process.env[key] === undefined) process.env[key] = value;
  }
}

export { parse as parseEnv };
