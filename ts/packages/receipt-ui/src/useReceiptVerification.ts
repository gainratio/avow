import type { JsonValue, SignedReceipt } from "@gainratio/avow";
import { useEffect, useState } from "react";
import type { ReceiptStatus, VerifyFn } from "./types.js";

/** A verdict and exactly what it is about, so that it is never shown for anything else. */
interface Verdict<S extends JsonValue> {
  readonly receipt: SignedReceipt<S>;
  readonly expectedPublicKey: string;
  readonly verify: VerifyFn<S>;
  readonly status: ReceiptStatus;
}

/**
 * Drive a receipt through the four render states.
 *
 * Fail-closed by construction: the state is `checking` until exactly this receipt, key
 * and `verify` have a verdict, and the only transition to `verified` is the injected
 * `verify` resolving. A pin mismatch is caught up front — independent of any crypto —
 * so an untrusted signer is never even handed to the verifier. Any rejection lands on
 * `invalid`, and so does a malformed receipt: the pin check sits inside the guarded
 * path so a null receipt or a non-string key can never throw out of the effect and
 * crash the component.
 */
export function useReceiptVerification<S extends JsonValue>(
  receipt: SignedReceipt<S>,
  expectedPublicKey: string,
  verify: VerifyFn<S>,
): ReceiptStatus {
  const [verdict, setVerdict] = useState<Verdict<S>>();

  useEffect(() => {
    let active = true;
    const run = async (): Promise<void> => {
      let next: ReceiptStatus;
      try {
        // Hex is case-insensitive: pin by value, exactly as avow's verifySignature
        // does, so the same signer spelled in another case is not "untrusted".
        const receiptKey = (
          receipt as { public_key?: unknown } | null | undefined
        )?.public_key;
        if (typeof receiptKey !== "string") {
          // A receipt with no usable key is malformed, not an untrusted signer.
          next = "invalid";
        } else if (
          receiptKey.toLowerCase() !== expectedPublicKey.toLowerCase()
        ) {
          next = "wrong-key";
        } else {
          await verify(receipt, expectedPublicKey);
          next = "verified";
        }
      } catch {
        next = "invalid";
      }
      if (active) {
        setVerdict({ receipt, expectedPublicKey, verify, status: next });
      }
    };
    void run();
    return () => {
      active = false;
    };
  }, [receipt, expectedPublicKey, verify]);

  const isCurrent =
    verdict !== undefined &&
    verdict.receipt === receipt &&
    verdict.expectedPublicKey === expectedPublicKey &&
    verdict.verify === verify;
  return isCurrent ? verdict.status : "checking";
}
