import { err, ok, type Result } from "./result.js";
import type { TenantId } from "./lifecycle.js";

export type EmployeeRole = "ops_analyst" | "fraud_analyst" | "credit_underwriter";

export type ToolName =
  | "get_merchant_settlement"
  | "open_med_dispute"
  | "get_zone_health_summary"
  | "approve_credit_limit"
  | "override_fraud_block";

const AuthorizedBrand = Symbol("AuthorizedToolCall");

export interface AuthorizedToolCall<T extends TenantId, R extends ToolName> {
  readonly [AuthorizedBrand]: true;
  readonly tenantId: T;
  readonly role: EmployeeRole;
  readonly tool: R;
}

export type RbacDeniedError = {
  readonly code: "RBAC_DENIED";
  readonly tenantId: TenantId;
  readonly role: EmployeeRole;
  readonly tool: ToolName;
};

const POLICY_MATRIX: Readonly<Record<TenantId, Readonly<Record<EmployeeRole, readonly ToolName[]>>>> = {
  internal_ops_agent: {
    ops_analyst: ["get_merchant_settlement", "open_med_dispute", "get_zone_health_summary"],
    fraud_analyst: ["get_zone_health_summary"],
    credit_underwriter: ["get_zone_health_summary"],
  },
  payments_fraud: {
    ops_analyst: [],
    fraud_analyst: ["override_fraud_block", "get_zone_health_summary"],
    credit_underwriter: [],
  },
  credit_risk: {
    ops_analyst: [],
    fraud_analyst: [],
    credit_underwriter: ["approve_credit_limit", "get_zone_health_summary"],
  },
};

export function isAuthorizedToolCall(value: unknown): value is AuthorizedToolCall<TenantId, ToolName> {
  if (value === null || typeof value !== "object") {
    return false;
  }
  return (value as Record<symbol, unknown>)[AuthorizedBrand] === true;
}

export function authorizeToolCall<T extends TenantId, R extends ToolName>(
  tenantId: T,
  role: EmployeeRole,
  tool: R,
): Result<AuthorizedToolCall<T, R>, RbacDeniedError> {
  if (!Object.hasOwn(POLICY_MATRIX, tenantId)) {
    return err({ code: "RBAC_DENIED", tenantId, role, tool });
  }
  const tenantPolicies = POLICY_MATRIX[tenantId];
  if (!Object.hasOwn(tenantPolicies, role)) {
    return err({ code: "RBAC_DENIED", tenantId, role, tool });
  }
  const allowed = tenantPolicies[role];
  if (!allowed.includes(tool)) {
    return err({ code: "RBAC_DENIED", tenantId, role, tool });
  }
  const token = Object.freeze({
    [AuthorizedBrand]: true as const,
    tenantId,
    role,
    tool,
  });
  return ok(token as AuthorizedToolCall<T, R>);
}
