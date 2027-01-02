import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { JsonValue } from "./canonical.js";
import {
  AvowError,
  InputInvalid,
  PayloadHashMismatch,
  ReceiptSchemaMismatch,
  SignatureBytesInvalid,
  SignatureInvalid,
  SignerMismatch,
} from "./errors.js";
import { generateSeedHex, publicKeyHex } from "./keys.js";
import {
  parseReceipt,
  RECEIPT_SCHEMA,
  type SignedReceipt,
  signPayload,
  verifySignature,
} from "./receipt.js";

interface ReceiptVector {
  schema: "avow.receipt/v1";
  payload: JsonValue;
  payload_hash: string;
  signature: string;
}

interface ReceiptVectors {
  seed_hex: string;
  public_key: string;
  receipts: ReceiptVector[];
}

interface ReceiptTextVector {
  name: string;
  code: string;
  public_key: string;
  text: string;
}

function readVectors<T>(name: string): T {
  const file = new URL(`../../testdata/vectors/${name}`, import.meta.url);
  return JSON.parse(readFileSync(file, "utf8")) as T;
}

const data = readVectors<ReceiptVectors>("receipts.json");
const receiptVectors = data.receipts;
const receiptTexts = readVectors<ReceiptTextVector[]>("receipt_texts.json");

const WRONG_KEY =
  "0000000000000000000000000000000000000000000000000000000000000000";

function jsonShape(value: JsonValue): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  return typeof value;
}

describe("Python-signed receipts verify in TypeScript", () => {
  it("contains at least one receipt vector", () => {
    expect(receiptVectors.length).toBeGreaterThan(0);
  });

  it("covers every supported top-level JSON shape", () => {
    const shapes = new Set(
      receiptVectors.map((receipt) => jsonShape(receipt.payload)),
    );
    expect([...shapes].sort()).toEqual([
      "array",
      "boolean",
      "null",
      "number",
      "object",
      "string",
    ]);
  });

  for (const [i, r] of receiptVectors.entries()) {
    it(`receipt ${i} verifies under the pinned key`, async () => {
      await expect(
        verifySignature(
          {
            schema: r.schema,
            payload: r.payload,
            payload_hash: r.payload_hash,
            public_key: data.public_key,
            signature: r.signature,
          },
          data.public_key,
        ),
      ).resolves.toBeUndefined();
    });

    it(`receipt ${i} is REJECTED under a wrong pinned key`, async () => {
      await expect(
        verifySignature(
          {
            schema: r.schema,
            payload: r.payload,
            payload_hash: r.payload_hash,
            public_key: data.public_key,
            signature: r.signature,
          },
          WRONG_KEY,
        ),
      ).rejects.toThrow(SignatureInvalid);
    });

    it(`receipt ${i} is REJECTED when the payload is tampered`, async () => {
      const tampered = {
        ...(r.payload as Record<string, JsonValue>),
        kind: "forged",
      };
      await expect(
        verifySignature(
          {
            schema: r.schema,
            payload: tampered,
            payload_hash: r.payload_hash,
            public_key: data.public_key,
            signature: r.signature,
          },
          data.public_key,
        ),
      ).rejects.toThrow(PayloadHashMismatch);
    });
  }
});

describe("TypeScript signing reproduces Python signatures byte-for-byte", () => {
  it("re-signs each vector with the fixed seed to the identical signature", async () => {
    for (const r of receiptVectors) {
      const receipt = await signPayload(r.payload, data.seed_hex);
      expect(receipt.schema).toBe(r.schema);
      expect(receipt.signature).toBe(r.signature);
      expect(receipt.payload_hash).toBe(r.payload_hash);
      expect(receipt.public_key).toBe(data.public_key);
    }
  });

  it("derives the vector public key from the fixed seed", async () => {
    expect(await publicKeyHex(data.seed_hex)).toBe(data.public_key);
  });
});

describe("receipt snapshots", () => {
  it("detaches nested caller state before the first asynchronous boundary", async () => {
    const payload = {
      nested: { value: "before" },
      tags: ["sealed"],
    };

    const pending = signPayload(payload, data.seed_hex);
    payload.nested.value = "after";
    payload.tags.push("mutated");
    const receipt = await pending;

    expect(receipt.payload).toEqual({
      nested: { value: "before" },
      tags: ["sealed"],
    });
    await expect(
      verifySignature(receipt, receipt.public_key),
    ).resolves.toBeUndefined();
  });

  it("translates a failing caller property read to the coded JSON error", async () => {
    const payload = Object.defineProperty({}, "broken", {
      enumerable: true,
      get() {
        throw new Error("caller data must not escape");
      },
    }) as JsonValue;
    await expect(signPayload(payload, data.seed_hex)).rejects.toMatchObject({
      code: "avow.canonicalization_failed",
    });
  });
});

describe("verification snapshots", () => {
  it.each([undefined, "", "avow.receipt/v0"])(
    "rejects a receipt whose schema is %s while signed fields remain unchanged",
    async (schema) => {
      const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
      const forged = { ...receipt, schema } as unknown as SignedReceipt<
        typeof receipt.payload
      >;

      await expect(
        verifySignature(forged, receipt.public_key),
      ).rejects.toMatchObject({ code: "avow.receipt_schema_mismatch" });
      await expect(verifySignature(forged, receipt.public_key)).rejects.toThrow(
        ReceiptSchemaMismatch,
      );
    },
  );

  it("exports the exact versioned receipt schema", async () => {
    const receipt = await signPayload({ state: "sealed" }, data.seed_hex);

    expect(RECEIPT_SCHEMA).toBe("avow.receipt/v1");
    expect(receipt.schema).toBe(RECEIPT_SCHEMA);
  });

  it("rejects a payload changed between hash and signature verification", async () => {
    const seed = data.seed_hex;
    const before = { state: "before" };
    const after = { state: "after" };
    const beforeReceipt = await signPayload(before, seed);
    const afterReceipt = await signPayload(after, seed);
    const mutable = { state: "before" };
    const inconsistent = {
      ...beforeReceipt,
      payload: mutable,
      signature: afterReceipt.signature,
    };

    const pending = verifySignature(inconsistent, beforeReceipt.public_key);
    mutable.state = "after";

    await expect(pending).rejects.toThrow(SignatureInvalid);
  });
});

describe("malformed receipts fail closed with a coded error", () => {
  it.each([
    ["a null receipt", null],
    ["a string receipt", "not a receipt"],
  ])("rejects %s without leaking a TypeError", async (_name, malformed) => {
    await expect(
      verifySignature(
        malformed as unknown as SignedReceipt<JsonValue>,
        data.public_key,
      ),
    ).rejects.toMatchObject({ code: "avow.input.invalid" });
  });

  it("rejects a receipt whose envelope field is not a string", async () => {
    const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
    const malformed = {
      ...receipt,
      public_key: 42,
    } as unknown as SignedReceipt<typeof receipt.payload>;
    await expect(
      verifySignature(malformed, receipt.public_key),
    ).rejects.toMatchObject({ code: "avow.input.invalid" });
  });

  it("rejects a field beside the payload, because the signature doesn't cover it", async () => {
    const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
    const forged = { ...receipt, approved_by: "mallory" };
    await expect(
      verifySignature(forged, receipt.public_key),
    ).rejects.toMatchObject({ code: "avow.input.invalid" });
  });
});

/** The code that this package gives for a receipt text, success included. */
async function codeFor(text: string, publicKey: string): Promise<string> {
  try {
    await verifySignature(parseReceipt(text), publicKey);
    return "avow.verify.ok";
  } catch (error) {
    if (error instanceof AvowError) return error.code;
    throw error;
  }
}

describe("a receipt that arrives as text gets the answer of `avow verify`", () => {
  it("reads every text that the Python suite reads", () => {
    expect(receiptTexts.length).toBe(66);
  });

  it.each(receiptTexts)("$name: $code", async (vector) => {
    const code = await codeFor(vector.text, vector.public_key);
    expect(code).toBe(vector.code);
  });

  it("refuses another schema while reading, before any signature is checked", async () => {
    const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
    const text = JSON.stringify({ ...receipt, schema: "avow.receipt/v2" });
    expect(() => parseReceipt(text)).toThrow(ReceiptSchemaMismatch);
  });

  it.each(["nested_200_levels_deep", "nested_200_levels_deep_in_a_later_item"])(
    "signs and checks no record that is %s",
    async (tooDeep) => {
      const vector = receiptTexts.find(({ name }) => name === tooDeep);
      const receipt = JSON.parse(
        vector?.text ?? "",
      ) as SignedReceipt<JsonValue>;
      const refusal = { code: "avow.canonicalization_failed" };
      await expect(
        verifySignature(receipt, receipt.public_key),
      ).rejects.toMatchObject(refusal);
      await expect(
        signPayload(receipt.payload, data.seed_hex),
      ).rejects.toMatchObject(refusal);
    },
  );

  it("refuses nesting too deep to read with a code, not a RangeError", async () => {
    const receipt = await signPayload("deep", data.seed_hex);
    const deep = "[".repeat(100_000) + "]".repeat(100_000);
    const text = JSON.stringify(receipt).replace('"deep"', deep);
    expect(await codeFor(text, receipt.public_key)).toBe("avow.input.invalid");
  });

  it("reads a very long string, which one pattern for a whole string cannot", async () => {
    // V8 gives up on such a pattern at about 8.4 million characters.
    const payload = "x".repeat(9_000_000);
    const receipt = await signPayload("short", data.seed_hex);
    const text = JSON.stringify({ ...receipt, payload });
    expect(parseReceipt(text).payload).toHaveLength(payload.length);
  });
});

describe("a refusal says what is wrong", () => {
  const vectorNamed = (name: string): ReceiptTextVector => {
    const vector = receiptTexts.find((candidate) => candidate.name === name);
    if (vector === undefined) throw new Error(`no receipt text ${name}`);
    return vector;
  };

  it.each([
    ["payload_field_twice", "approved_by"],
    ["other_fields_between_the_copies", "release"],
    ["escaped_name", "approved_by"],
    ["field_deep_in_a_list", "name"],
    ["whole_payload_twice", "payload"],
  ])("names the field that is given twice in %s", (name, field) => {
    expect(() => parseReceipt(vectorNamed(name).text)).toThrow(
      `the field "${field}" appears twice`,
    );
  });

  it.each([
    [{ id: 7 }, '"id" is not part of a receipt'],
    [{ public_key: 42 }, '"public_key" is missing or not a string'],
    [{ signature: undefined }, '"signature" is missing or not a string'],
  ])("names the field that %j gets wrong", async (change, reason) => {
    const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
    const changed = { ...receipt, ...change } as unknown as typeof receipt;
    await expect(verifySignature(changed, receipt.public_key)).rejects.toThrow(
      reason,
    );
  });

  it("names the payload when it is missing", () => {
    expect(() => parseReceipt(vectorNamed("payload_removed").text)).toThrow(
      'the receipt has no "payload"',
    );
  });

  it.each(["weak_key_of_order_4", "odd_key_plus_order_8"])(
    "blames the public key, not the record, for %s",
    async (name) => {
      const { text, public_key } = vectorNamed(name);
      await expect(
        verifySignature(parseReceipt(text), public_key),
      ).rejects.toThrow("the public key is malformed or weak");
    },
  );

  it("asks for text when it gets the bytes of a file", () => {
    const bytes = Buffer.from(vectorNamed("untouched").text);
    const read = () => parseReceipt(bytes as unknown as string);
    expect(read).toThrow(InputInvalid);
    expect(read).toThrow("as a string, not as bytes or an object");
  });
});

describe("a copied receipt", () => {
  it.each([
    [
      "a false field",
      '"__proto__":{"approved_by":"mallory"},"schema":"avow.receipt/v1"',
      '"approved_by" is not part of a receipt',
    ],
    [
      "another schema",
      '"__proto__":{"schema":"avow.receipt/v2"}',
      "receipt schema is missing or unsupported",
    ],
  ])(
    "can't hide %s in its prototype, where Object.assign puts __proto__",
    async (_name, hidden, reason) => {
      const receipt = await signPayload({ state: "sealed" }, data.seed_hex);
      const text = JSON.stringify(receipt).replace(
        '"schema":"avow.receipt/v1"',
        hidden,
      );
      const copy = Object.assign({}, JSON.parse(text));
      await expect(verifySignature(copy, receipt.public_key)).rejects.toThrow(
        reason,
      );
    },
  );
});

describe("round-trip with a freshly generated key", () => {
  it("signs and verifies a subject, and a swapped signer is rejected", async () => {
    const seed = generateSeedHex();
    const subject: JsonValue = { kind: "score", score: 0.5, tags: ["a", "b"] };
    const receipt = await signPayload(subject, seed);
    await expect(
      verifySignature(receipt, receipt.public_key),
    ).resolves.toBeUndefined();

    const other = await publicKeyHex(generateSeedHex());
    await expect(verifySignature(receipt, other)).rejects.toThrow(
      SignatureInvalid,
    );
  });

  it("verifies when the pinned key differs only in hex case", async () => {
    // Mirrors Python tests/test_receipt.py: hex identity is case-insensitive,
    // not spelling-bound, so an UPPERCASE pinned key and the lowercase embedded
    // key are the SAME signer and must verify — not read as a SignerMismatch.
    const seed = generateSeedHex();
    const subject: JsonValue = { kind: "score", score: 0.5, tags: ["a"] };
    const receipt = await signPayload(subject, seed);
    await expect(
      verifySignature(receipt, receipt.public_key.toUpperCase()),
    ).resolves.toBeUndefined();
  });

  it("refuses a key with a space in it, even if the receipt has the same", async () => {
    const receipt = await signPayload("sealed", data.seed_hex);
    const spaced = `${receipt.public_key.slice(0, 2)} ${receipt.public_key.slice(2)}`;
    await expect(
      verifySignature({ ...receipt, public_key: spaced }, spaced),
    ).rejects.toMatchObject({ code: "avow.signature_invalid" });
  });

  it("rejects a valid-hash receipt whose signature is corrupted", async () => {
    const seed = generateSeedHex();
    const subject: JsonValue = { kind: "score", score: 0.25, tags: [] };
    const receipt = await signPayload(subject, seed);
    // Replace the whole signature with a fixed all-zero 64-byte signature —
    // never coincidentally equal to a real one — matching the Python side
    // (tests/test_verify.py: `"signature": "00" * 64`). Flipping only the
    // final byte is unsound: Ed25519 signatures satisfy S < L ≈ 2^252, so
    // that byte is already 0x00 roughly 1 in 16 times, making the
    // "corruption" a no-op and the test flaky.
    const corrupted = {
      ...receipt,
      signature: "00".repeat(64),
    };
    await expect(
      verifySignature(corrupted, receipt.public_key),
    ).rejects.toThrow(SignatureInvalid);
  });

  it("fails closed (coded) when the signature hex is malformed", async () => {
    const seed = generateSeedHex();
    const subject: JsonValue = { kind: "score", score: 0.75, tags: [] };
    const receipt = await signPayload(subject, seed);
    // Not valid signature bytes — the verify call throws; we must catch and
    // re-raise a coded SignatureInvalid, never leak the raw error.
    const malformed = { ...receipt, signature: "zz" };
    await expect(
      verifySignature(malformed, receipt.public_key),
    ).rejects.toMatchObject({ code: "avow.signature_invalid" });
  });
});

// Mirrors Python tests/test_verify.py. The `code` strings are a cross-language
// contract (see ts/README.md), so the provenance/tamper split must be identical
// on both sides: an untrusted signer is `avow.signer_mismatch` in either language.
describe("a wrong signer is coded apart from wrong signature bytes", () => {
  it("codes a pinned-key mismatch as a provenance failure", async () => {
    const receipt = await signPayload(
      { kind: "score", score: 0.5 } satisfies JsonValue,
      generateSeedHex(),
    );
    const untrusted = await publicKeyHex(generateSeedHex());
    await expect(verifySignature(receipt, untrusted)).rejects.toMatchObject({
      code: "avow.signer_mismatch",
    });
    await expect(verifySignature(receipt, untrusted)).rejects.toThrow(
      SignerMismatch,
    );
  });

  it("codes corrupted signature bytes as a tamper failure", async () => {
    const seed = generateSeedHex();
    const receipt = await signPayload(
      { kind: "score", score: 0.25 } satisfies JsonValue,
      seed,
    );
    const corrupted = { ...receipt, signature: "00".repeat(64) };
    // Keeps the published `avow.signature_invalid` — the code this case has
    // always carried; only the provenance case above gets a new one.
    await expect(
      verifySignature(corrupted, receipt.public_key),
    ).rejects.toMatchObject({ code: "avow.signature_invalid" });
    await expect(
      verifySignature(corrupted, receipt.public_key),
    ).rejects.toThrow(SignatureBytesInvalid);
  });

  it("keeps both causes catchable as the published SignatureInvalid base", () => {
    // The split is additive: `instanceof SignatureInvalid` still catches both,
    // so code written against the published 0.1.0 base keeps working.
    expect(new SignerMismatch("x")).toBeInstanceOf(SignatureInvalid);
    expect(new SignatureBytesInvalid("x")).toBeInstanceOf(SignatureInvalid);
    expect(new SignerMismatch("x").code).not.toBe(
      new SignatureBytesInvalid("x").code,
    );
  });
});

// Mirrors Python tests/test_verify.py. A signature binds content to a signer; it
// cannot bind it to an OCCASION. This package ships the envelope ONLY — there is no
// ledger in the browser build — so a browser caller who needs replay defence must
// hold that state itself. Saying so is the whole point of these two tests.
describe("freshness is outside what a signature can prove", () => {
  it("re-verifies a replayed receipt forever, because it holds no memory", async () => {
    const seed = generateSeedHex();
    const receipt = await signPayload(
      { kind: "score", score: 0.5 } satisfies JsonValue,
      seed,
    );
    // Captured on the wire by anyone who saw it, then presented again, unchanged.
    const replayed = JSON.parse(JSON.stringify(receipt));
    expect(JSON.stringify(replayed)).toBe(JSON.stringify(receipt));
    for (let i = 0; i < 50; i += 1) {
      await expect(
        verifySignature(replayed, receipt.public_key),
      ).resolves.toBeUndefined();
    }
  });

  it("never names or codes a tamper failure as 'replay'", async () => {
    const seed = generateSeedHex();
    const receipt = await signPayload(
      { kind: "score", score: 0.5 } satisfies JsonValue,
      seed,
    );
    // A payload edited behind its untouched hash field: TAMPER, not replay.
    const tampered = { ...receipt, payload: { kind: "score", score: 0.99 } };
    let caught: AvowError | undefined;
    try {
      await verifySignature(tampered as typeof receipt, receipt.public_key);
    } catch (error) {
      caught = error as AvowError;
    }
    // The name is a claim, held to the same bar as a sentence in the README: this
    // envelope detects replay nowhere, so nothing in it may be called "replay".
    expect(caught).toBeInstanceOf(PayloadHashMismatch);
    expect(caught?.constructor.name.toLowerCase()).not.toContain("replay");
    expect(caught?.code).not.toContain("replay");
    expect(caught?.code).toBe("avow.payload_hash_mismatch");
  });
});
