/**
 * Read JSON text without letting a repeated field through: the twin of Python
 * `avow._json_text`.
 *
 * `JSON.parse` keeps the last copy of a repeated field, drops the others, and
 * has no way to say so. So once it has accepted the text, this walks through it
 * again and remembers the names that each open object has given so far.
 */

import { MAX_RECORD_DEPTH } from "./canonical.js";
import { InputInvalid } from "./errors.js";

/** The receipt around a record is one level more. */
const MAX_TEXT_DEPTH = MAX_RECORD_DEPTH + 1;
/** What gives JSON text its structure. An escape counts, because it can hide a quote. */
const MARKS = /\\.|[":{}[\]]/g;

/** Yield each bracket of valid JSON text, and each field's name as written, with its quotes. */
function* structure(json: string): Generator<string> {
  let start = -1; // where the string began that we are in, if we are in one
  let string = "";
  for (const { 0: mark, index } of json.matchAll(MARKS)) {
    if (mark === '"') {
      if (start >= 0) string = json.slice(start, index + 1);
      start = start < 0 ? index : -1;
    } else if (start < 0) {
      yield mark === ":" ? string : mark;
    }
  }
}

/** The first name that one object in valid JSON text gives twice, if there is one. */
function repeatedName(json: string): string | undefined {
  const open: Set<string>[] = [];
  for (const token of structure(json)) {
    if (token === "{" || token === "[") open.push(new Set());
    else if (token === "}" || token === "]") open.pop();
    else {
      const name: string = JSON.parse(token);
      const given = open.at(-1);
      if (given?.has(name)) return name;
      given?.add(name);
    }
  }
  return undefined;
}

/** Whether anything in a JSON value sits inside more than `levels` lists and objects. */
function isDeeperThan(levels: number, value: unknown): boolean {
  if (levels < 0) return true;
  if (typeof value !== "object" || value === null) return false;
  return Object.values(value).some((item) => isDeeperThan(levels - 1, item));
}

/** `JSON.parse`, except that it refuses a field given twice, and text that Python finds too deep. */
export function parseJsonText(text: string): unknown {
  if (typeof text !== "string") {
    throw new InputInvalid("pass it as a string, not as bytes or an object");
  }
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (cause) {
    throw new InputInvalid("the text is not JSON", { cause });
  }
  const repeated = repeatedName(text);
  if (repeated !== undefined) {
    throw new InputInvalid(
      `the field ${JSON.stringify(repeated)} appears twice in one object`,
    );
  }
  if (isDeeperThan(MAX_TEXT_DEPTH, value)) {
    throw new InputInvalid(
      `the text is nested more than ${MAX_TEXT_DEPTH} levels deep`,
    );
  }
  return value;
}
