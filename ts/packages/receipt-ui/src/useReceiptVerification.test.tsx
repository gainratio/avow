import {
  generateSeedHex,
  publicKeyHex,
  type SignedReceipt,
  signPayload,
  verifySignature,
} from "@gainratio/avow";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeAll, expect, it } from "vitest";
import type { ReceiptStatus, VerifyFn } from "./types.js";
import { useReceiptVerification } from "./useReceiptVerification.js";

type Approval = { approved_by: string };

interface Inputs {
  receipt: SignedReceipt<Approval>;
  expectedPublicKey: string;
  verify: VerifyFn<Approval>;
}

let good: Inputs;
let changes: Record<"receipt" | "key" | "verifier", Inputs>;

beforeAll(async () => {
  const seed = generateSeedHex();
  const receipt = await signPayload({ approved_by: "dana" }, seed);
  const verify: VerifyFn<Approval> = (one, key) => verifySignature(one, key);
  good = { receipt, expectedPublicKey: await publicKeyHex(seed), verify };
  const tampered = { ...receipt, payload: { approved_by: "mallory" } };
  const otherKey = await publicKeyHex(generateSeedHex());
  const refuse = () => Promise.reject(new Error("refused"));
  changes = {
    receipt: { ...good, receipt: tampered },
    key: { ...good, expectedPublicKey: otherKey },
    verifier: { ...good, verify: refuse },
  };
});

it.each([
  ["receipt", "invalid"],
  ["key", "wrong-key"],
  ["verifier", "invalid"],
] as const)(
  "never shows an old verdict next to a new %s",
  async (change, end) => {
    // Given a receipt that checked out
    const shown: ReceiptStatus[] = [];
    const { rerender } = renderHook(
      ({ receipt, expectedPublicKey, verify }: Inputs) =>
        shown.push(useReceiptVerification(receipt, expectedPublicKey, verify)),
      { initialProps: good },
    );
    await waitFor(() => expect(shown).toEqual(["checking", "verified"]));
    // When one of the three things it was checked with changes
    rerender(changes[change]);
    // Then nothing says "verified" any more, from the first render on
    await waitFor(() => expect(shown.at(-1)).toBe(end));
    expect(shown).toEqual(["checking", "verified", "checking", end]);
  },
);
