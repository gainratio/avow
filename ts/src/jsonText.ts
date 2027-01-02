/**
 * Read JSON text without letting a repeated field through: the twin of Python
 * `avow._json_text`.
 *
 * `JSON.parse` keeps the last copy of a repeated field, drops the others, and
 * has no way to say so. Written out again, its result names every field once. So
 * text that names more fields than that result gave at least one of them twice.
 */

import { InputInvalid } from "./errors.js";

/** Count the fields that JSON text names: one colon each, once strings are gone. */
function countFields(json: string): number {
  // Escapes go first, so every quote that is left opens or closes a string. One
  // pattern for a whole string would overflow the stack on a very long one.
  const withoutStrings = json.replace(/\\./g, "").replace(/"[^"]*"/g, "");
  return withoutStrings.split(":").length - 1;
}

/** `JSON.parse`, except that a field given twice is refused. */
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
  return value;
}
