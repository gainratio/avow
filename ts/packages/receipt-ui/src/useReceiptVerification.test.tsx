import {
  generateSeedHex,
  publicKeyHex,
  type SignedReceipt,
  signPayload,
  verifySignature,
} from "@gainratio/avow";
import { act, renderHook, waitFor } from "@testing-library/react";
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

it("ignores the check of an old receipt that ends after the one of the new receipt", async () => {
  // Given a receipt whose check takes long
  let endOldCheck = (): void => {};
  const oldCheck = new Promise<void>((resolve) => {
    endOldCheck = resolve;
  });
  const verify: VerifyFn<Approval> = (one, key) =>
    one === good.receipt ? oldCheck : verifySignature(one, key);
  const { result, rerender } = renderHook(
    ({ receipt }: Pick<Inputs, "receipt">) =>
      useReceiptVerification(receipt, good.expectedPublicKey, verify),
    { initialProps: { receipt: good.receipt } },
  );
  // When another receipt takes its place, and the old check ends after the new one
  rerender({ receipt: changes.receipt.receipt });
  await waitFor(() => expect(result.current).toBe("invalid"));
  await act(async () => endOldCheck());
  // Then the verdict about the new receipt stays
  expect(result.current).toBe("invalid");
});
