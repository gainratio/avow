/**
 * Read JSON text without letting a repeated field through: the twin of Python
 * `avow._json_text`.
 *
 * `JSON.parse` keeps the last copy of a repeated field, drops the others, and
 * has no way to say so. Written out again, its result names every field once. So
 * text that names more fields than that result gave at least one of them twice.
 */

import { MAX_RECORD_DEPTH } from "./canonical.js";
import { InputInvalid } from "./errors.js";

/** The receipt around a record is one level more. */
const MAX_TEXT_DEPTH = MAX_RECORD_DEPTH + 1;

/** Count the fields that JSON text names: one colon each, once strings are gone. */
function countFields(json: string): number {
  // Escapes go first, so every quote that is left opens or closes a string. One
  // pattern for a whole string would overflow the stack on a very long one.
  const withoutStrings = json.replace(/\\./g, "").replace(/"[^"]*"/g, "");
  return withoutStrings.split(":").length - 1;
}

/** Whether anything in a JSON value sits inside more than `levels` lists and objects. */
function isDeeperThan(levels: number, value: unknown): boolean {
  if (levels < 0) return true;
  if (typeof value !== "object" || value === null) return false;
  return Object.values(value).some((item) => isDeeperThan(levels - 1, item));
}

/** `JSON.parse`, except that it refuses a field given twice, and text that Python finds too deep. */
export function parseJsonText(text: string): unknown {
  let value: unknown;
  let rewritten: string;
  try {
    value = JSON.parse(text);
    rewritten = JSON.stringify(value);
  } catch (cause) {
    throw new InputInvalid("text is not readable JSON", { cause });
  }
  if (countFields(text) !== countFields(rewritten)) {
    throw new InputInvalid("a JSON object gives the same field twice");
  }
  if (isDeeperThan(MAX_TEXT_DEPTH, value)) {
    throw new InputInvalid(
      `text is nested more than ${MAX_TEXT_DEPTH} levels deep`,
    );
  }
  return value;
}
