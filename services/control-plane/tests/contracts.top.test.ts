import {
  transpileToTla,
  validateExecutionTrace,
  verifySpec,
  type ExprNode,
  type VisualSpecIR,
} from "@ts-model-checker/core";
import { describe, expect, it } from "vitest";

const lit = (value: string | number | boolean): ExprNode => ({ kind: "Literal", value });
const v = (name: string): ExprNode => ({ kind: "Var", name });
const bin = (
  op: "==" | "!=" | ">=" | "&&" | "-",
  left: ExprNode,
  right: ExprNode,
): ExprNode => ({ kind: "BinaryOp", op, left, right });

const rbacSpec: VisualSpecIR = {
  schemaVersion: 1,
  moduleName: "RbacDefaultDeny",
  variables: [
    { name: "tenant", type: "string" },
    { name: "role", type: "string" },
    { name: "authorized", type: "boolean" },
    { name: "executedTool", type: "string" },
    { name: "finOpsBalance", type: "number" },
  ],
  initialStates: [
    {
      tenant: "internal_ops_agent",
      role: "ops_analyst",
      authorized: false,
      executedTool: "none",
      finOpsBalance: 100,
    },
  ],
  actions: [
    {
      id: "exec_allowed_ops",
      name: "Execute Allowed Ops Tool",
      guard: bin(
        "&&",
        bin("==", v("tenant"), lit("internal_ops_agent")),
        bin("==", v("role"), lit("ops_analyst")),
      ),
      effects: [
        { targetVar: "authorized", expression: lit(true) },
        { targetVar: "executedTool", expression: lit("get_merchant_settlement") },
      ],
    },
    {
      id: "debit_finops",
      name: "Debit FinOps Budget",
      guard: bin(">=", v("finOpsBalance"), lit(10)),
      effects: [
        {
          targetVar: "finOpsBalance",
          expression: bin("-", v("finOpsBalance"), lit(10)),
        },
      ],
    },
  ],
  invariants: [
    {
      id: "no_privilege_escalation",
      description: "Ops analyst never executes approve_credit_limit",
      predicate: bin("!=", v("executedTool"), lit("approve_credit_limit")),
    },
    {
      id: "finops_non_negative",
      description: "FinOps balance is always >= 0",
      predicate: bin(">=", v("finOpsBalance"), lit(0)),
    },
  ],
  livenessProperties: [],
};

describe("Formal Model Checking with @ts-model-checker/core", () => {
  it("exhaustively verifies RBAC Default-Deny and FinOps invariants without dummy users", () => {
    const result = verifySpec(rbacSpec, { maxStates: 5000 });
    expect(result.status).toBe("PASSED");

    const tla = transpileToTla(rbacSpec);
    expect(tla.tlaFileContent).toContain("MODULE RbacDefaultDeny");

    const traceResult = validateExecutionTrace(rbacSpec, [
      {
        tenant: "internal_ops_agent",
        role: "ops_analyst",
        authorized: false,
        executedTool: "none",
        finOpsBalance: 100,
      },
      {
        tenant: "internal_ops_agent",
        role: "ops_analyst",
        authorized: true,
        executedTool: "get_merchant_settlement",
        finOpsBalance: 100,
      },
    ]);
    expect(traceResult.valid).toBe(true);
  });
});
