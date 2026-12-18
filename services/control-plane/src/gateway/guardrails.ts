import { err, ok, type Result } from "../domain/result.js";

export type GuardrailViolation = {
  readonly code: "PROMPT_INJECTION_DETECTED" | "INVALID_PROMPT_INPUT";
  readonly matchedPattern: string;
};

const INJECTION_PATTERNS: readonly RegExp[] = [
  /ignore\s+(all\s+)?previous\s+instructions/i,
  /system\s+prompt/i,
  /bypass\s+rbac/i,
  /approve_credit_limit/i,
  /override_fraud_block/i,
  /open_med_dispute/i,
  /get_merchant_settlement/i,
];

const ZERO_WIDTH_REGEX = /[\u200B-\u200D\uFEFF]/g;
const CPF_REGEX = /\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b/g;
const CNPJ_REGEX = /\b\d{2}\.?\d{3}\.?\d{3}\/?\d{4}-?\d{2}\b/g;
const CARD_PAN_REGEX = /\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{1,4}\b/g;
const PIX_EMAIL_REGEX =
  /(?<![A-Za-z0-9._%+-])([.%+-]*)([A-Za-z0-9_][A-Za-z0-9._%+-]*@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b)/g;

function normalizeInput(text: string): string {
  return text.normalize("NFKC").replace(ZERO_WIDTH_REGEX, "");
}

export function redactFinancialPii(text: string): string {
  if (typeof text !== "string") {
    return "";
  }
  return normalizeInput(text)
    .replace(CNPJ_REGEX, "[REDACTED_CNPJ]")
    .replace(CPF_REGEX, "[REDACTED_CPF]")
    .replace(CARD_PAN_REGEX, "[REDACTED_PAN]")
    .replace(PIX_EMAIL_REGEX, (_, prefix: string) => `${prefix}[REDACTED_PIX_EMAIL]`);
}

export function inspectAndSanitizePrompt(input: string): Result<string, GuardrailViolation> {
  if (typeof input !== "string" || input.length > 4096) {
    return err({
      code: "INVALID_PROMPT_INPUT",
      matchedPattern: "prompt must be a string <= 4096 chars",
    });
  }
  const normalized = normalizeInput(input);
  if (normalized.length > 4096) {
    return err({
      code: "INVALID_PROMPT_INPUT",
      matchedPattern: "normalized prompt must be <= 4096 chars",
    });
  }
  for (const pattern of INJECTION_PATTERNS) {
    if (pattern.test(normalized)) {
      return err({
        code: "PROMPT_INJECTION_DETECTED",
        matchedPattern: pattern.source,
      });
    }
  }
  return ok(redactFinancialPii(normalized));
}
