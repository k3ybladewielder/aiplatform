import type { TenantId } from "../domain/lifecycle.js";
import { err, ok, type Result } from "../domain/result.js";
import { inspectAndSanitizePrompt, type GuardrailViolation } from "./guardrails.js";

export interface ChatRequest {
  readonly tenantId: TenantId;
  readonly prompt: string;
  readonly maxTokens: number;
}

export interface ChatResponse {
  readonly provider: "deterministic_mock";
  readonly tenantId: TenantId;
  readonly content: string;
  readonly tokensUsed: number;
  readonly remainingBudgetTokens: number;
}

export type GatewayError =
  | { readonly code: "FINOPS_BUDGET_EXCEEDED"; readonly tenantId: TenantId }
  | { readonly code: "INVALID_MAX_TOKENS"; readonly maxTokens: number }
  | GuardrailViolation;

export class ModelGateway {
  private readonly budgets = new Map<TenantId, number>();

  constructor(initialBudgets: Readonly<Record<TenantId, number>>) {
    for (const [k, v] of Object.entries(initialBudgets)) {
      const safe = Number.isFinite(v) ? Math.max(0, Math.floor(v)) : 0;
      this.budgets.set(k as TenantId, safe);
    }
  }

  getRemainingBudget(tenantId: TenantId): number {
    return this.budgets.get(tenantId) ?? 0;
  }

  complete(req: ChatRequest): Result<ChatResponse, GatewayError> {
    if (!Number.isInteger(req.maxTokens) || req.maxTokens < 10 || req.maxTokens > 4096) {
      return err({ code: "INVALID_MAX_TOKENS", maxTokens: req.maxTokens });
    }

    const current = this.getRemainingBudget(req.tenantId);
    if (current < 10) {
      return err({ code: "FINOPS_BUDGET_EXCEEDED", tenantId: req.tenantId });
    }

    const sanitized = inspectAndSanitizePrompt(req.prompt);
    if (!sanitized.ok) {
      return err(sanitized.error);
    }

    const estimatedTokens = Math.min(
      req.maxTokens,
      Math.max(10, Math.ceil(sanitized.value.length / 4)),
    );
    if (current < estimatedTokens) {
      return err({ code: "FINOPS_BUDGET_EXCEEDED", tenantId: req.tenantId });
    }

    const nextBudget = current - estimatedTokens;
    this.budgets.set(req.tenantId, nextBudget);

    return ok({
      provider: "deterministic_mock",
      tenantId: req.tenantId,
      content: `[${req.tenantId}] Processed safely: ${sanitized.value.slice(0, 256)}`,
      tokensUsed: estimatedTokens,
      remainingBudgetTokens: nextBudget,
    });
  }
}
