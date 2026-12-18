import { z } from "zod";
import type { TenantId } from "../domain/lifecycle.js";
import { isAuthorizedToolCall, type AuthorizedToolCall, type ToolName } from "../domain/rbac.js";
import { err, ok, type Result } from "../domain/result.js";

const TOOL_SCHEMAS = {
  get_merchant_settlement: z.object({
    merchantId: z.number().int().nonnegative().max(1_000_000_000),
  }).strict(),
  open_med_dispute: z.object({
    transactionId: z.string().min(1).max(128),
    reason: z.string().min(3).max(512),
  }).strict(),
  get_zone_health_summary: z.object({
    zoneId: z.number().int().min(0).max(11),
  }).strict(),
  approve_credit_limit: z.object({
    customerId: z.number().int().nonnegative().max(1_000_000_000),
    limitBrl: z.number().finite().positive().max(1_000_000),
  }).strict(),
  override_fraud_block: z.object({
    transactionId: z.string().min(1).max(128),
  }).strict(),
} as const;

export type McpExecutionError =
  | { readonly code: "INVALID_TOOL_ARGUMENTS"; readonly message: string }
  | { readonly code: "UNAUTHORIZED_TOOL_CALL"; readonly message: string };

export function executeAuthorizedTool<T extends TenantId, R extends ToolName>(
  auth: AuthorizedToolCall<T, R>,
  rawArgs: unknown,
): Result<{ readonly tool: R; readonly tenantId: T; readonly status: "executed" }, McpExecutionError> {
  if (!isAuthorizedToolCall(auth) || !Object.hasOwn(TOOL_SCHEMAS, auth.tool)) {
    return err({ code: "UNAUTHORIZED_TOOL_CALL", message: "Missing valid runtime authorization brand" });
  }
  const schema = TOOL_SCHEMAS[auth.tool];
  const parsed = schema.safeParse(rawArgs);
  if (!parsed.success) {
    return err({ code: "INVALID_TOOL_ARGUMENTS", message: parsed.error.message });
  }
  return ok({
    tool: auth.tool,
    tenantId: auth.tenantId,
    status: "executed",
  });
}
