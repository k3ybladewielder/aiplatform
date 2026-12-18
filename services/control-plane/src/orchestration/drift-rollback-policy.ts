import {
  rollbackModel,
  type CanaryModel,
  type ProductionModel,
  type RolledBackModel,
  type ShadowModel,
} from "../domain/lifecycle.js";

export interface ZoneDriftSignal {
  readonly zoneId: number;
  readonly psi: number;
  readonly ksPValue: number;
}

export type DriftAction =
  | { readonly kind: "NONE" }
  | { readonly kind: "ALERT_RETRAIN"; readonly zones: readonly number[] }
  | { readonly kind: "ROLLBACK"; readonly model: RolledBackModel };

export function evaluateRegionalDriftPolicy(
  model: ShadowModel | CanaryModel | ProductionModel,
  signals: readonly ZoneDriftSignal[],
  psiWarn = 0.1,
  psiCritical = 0.25,
): DriftAction {
  const criticalZones = signals.filter((s) => s.psi >= psiCritical).map((s) => s.zoneId);
  if (criticalZones.length > 0) {
    return {
      kind: "ROLLBACK",
      model: rollbackModel(
        model,
        `REGIONAL_DRIFT_CRITICAL: zones=[${criticalZones.join(",")}]`,
      ),
    };
  }

  const warnZones = signals
    .filter((s) => s.psi >= psiWarn || s.ksPValue < 0.01)
    .map((s) => s.zoneId);
  if (warnZones.length > 0) {
    return { kind: "ALERT_RETRAIN", zones: warnZones };
  }

  return { kind: "NONE" };
}
