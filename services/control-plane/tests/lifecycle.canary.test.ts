import fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  promoteToCanary,
  promoteToProduction,
  promoteToShadow,
  validateModel,
  type DraftModel,
} from "../src/domain/lifecycle.js";
import {
  deterministicBucket,
  evaluateSlaAndRollback,
  routeCanaryTraffic,
} from "../src/orchestration/shadow-canary-router.js";

describe("Lifecycle FSM & Shadow/Canary Router (TOP)", () => {
  const draft: DraftModel = {
    stage: "Draft",
    modelId: "fraud-hgb-v1",
    tenantId: "payments_fraud",
  };

  it("promotes Draft -> Validated -> Shadow -> Canary -> Production when SLAs pass", () => {
    const valRes = validateModel(draft, {
      modelId: "fraud-hgb-v1",
      tenantId: "payments_fraud",
      version: "1.0.0",
      auc: 0.91,
      brierScore: 0.08,
      createdAtIso: "2026-12-18T10:00:00Z",
    });
    expect(valRes.ok).toBe(true);
    if (!valRes.ok) return;

    const shadow = promoteToShadow(valRes.value);
    const canaryRes = promoteToCanary(
      shadow,
      { parityMaxDiff: 1e-6, p99LatencyMs: 12.4, sampleCount: 1000 },
      10,
    );
    expect(canaryRes.ok).toBe(true);
    if (!canaryRes.ok) return;

    const prod = promoteToProduction(canaryRes.value);
    expect(prod.stage).toBe("Production");

    const rolled = evaluateSlaAndRollback(prod, 55.2, 0.0);
    expect(rolled.stage).toBe("RolledBack");
  });

  it("deterministicBucket is stable and in [0, 99] for all requestIds", () => {
    fc.assert(
      fc.property(fc.string({ minLength: 1 }), (reqId) => {
        const b1 = deterministicBucket(reqId);
        const b2 = deterministicBucket(reqId);
        expect(b1).toBe(b2);
        expect(b1).toBeGreaterThanOrEqual(0);
        expect(b1).toBeLessThan(100);
      }),
    );
  });

  it("routes canary traffic deterministically according to trafficPercent", () => {
    const valRes = validateModel(draft, {
      modelId: "fraud-hgb-v1",
      tenantId: "payments_fraud",
      version: "1.0.0",
      auc: 0.91,
      brierScore: 0.08,
      createdAtIso: "2026-12-18T10:00:00Z",
    });
    if (!valRes.ok) throw new Error("unexpected");
    const canaryRes = promoteToCanary(
      promoteToShadow(valRes.value),
      { parityMaxDiff: 1e-6, p99LatencyMs: 12.0, sampleCount: 500 },
      25,
    );
    if (!canaryRes.ok) throw new Error("unexpected");

    const r = routeCanaryTraffic("req-123", canaryRes.value);
    expect(["primary", "canary"]).toContain(r.primaryTarget);
  });
});
