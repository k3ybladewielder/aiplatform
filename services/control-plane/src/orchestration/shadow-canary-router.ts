import {
  rollbackModel,
  type CanaryModel,
  type ProductionModel,
  type RolledBackModel,
  type ShadowModel,
} from "../domain/lifecycle.js";

export type RouteTarget = "primary" | "canary";

export function deterministicBucket(requestId: string): number {
  let hash = 2166136261;
  for (let i = 0; i < requestId.length; i += 1) {
    hash ^= requestId.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) % 100;
}

export function routeCanaryTraffic(
  requestId: string,
  canary: CanaryModel,
): { readonly primaryTarget: RouteTarget; readonly shadowTarget?: ShadowModel } {
  const bucket = deterministicBucket(requestId);
  return {
    primaryTarget: bucket < canary.trafficPercent ? "canary" : "primary",
  };
}

export function evaluateSlaAndRollback(
  model: ShadowModel | CanaryModel | ProductionModel,
  observedP99Ms: number,
  observedErrorRate: number,
): ShadowModel | CanaryModel | ProductionModel | RolledBackModel {
  if (observedP99Ms >= 50.0) {
    return rollbackModel(model, `SLA_VIOLATION: p99=${observedP99Ms.toFixed(2)}ms >= 50ms`);
  }
  if (observedErrorRate > 0.01) {
    return rollbackModel(
      model,
      `ERROR_RATE_VIOLATION: errorRate=${observedErrorRate.toFixed(4)} > 0.01`,
    );
  }
  return model;
}
