import { err, ok, type Result } from "./result.js";

export type TenantId = "payments_fraud" | "credit_risk" | "internal_ops_agent";

export interface ModelCard {
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly version: string;
  readonly auc: number;
  readonly brierScore: number;
  readonly createdAtIso: string;
}

export interface ShadowEvidence {
  readonly parityMaxDiff: number;
  readonly p99LatencyMs: number;
  readonly sampleCount: number;
}

export interface DraftModel {
  readonly stage: "Draft";
  readonly modelId: string;
  readonly tenantId: TenantId;
}

export interface ValidatedModel {
  readonly stage: "Validated";
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly modelCard: ModelCard;
}

export interface ShadowModel {
  readonly stage: "Shadow";
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly modelCard: ModelCard;
}

export interface CanaryModel {
  readonly stage: "Canary";
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly modelCard: ModelCard;
  readonly shadowEvidence: ShadowEvidence;
  readonly trafficPercent: number;
}

export interface ProductionModel {
  readonly stage: "Production";
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly modelCard: ModelCard;
  readonly shadowEvidence: ShadowEvidence;
}

export interface RolledBackModel {
  readonly stage: "RolledBack";
  readonly modelId: string;
  readonly tenantId: TenantId;
  readonly reason: string;
}

export type AnyModelState =
  | DraftModel
  | ValidatedModel
  | ShadowModel
  | CanaryModel
  | ProductionModel
  | RolledBackModel;

export type TransitionError = {
  readonly code: "INVALID_MODEL_CARD" | "SHADOW_SLA_VIOLATED" | "INVALID_CANARY_PERCENT";
  readonly message: string;
};

export function validateModel(
  draft: DraftModel,
  card: ModelCard,
): Result<ValidatedModel, TransitionError> {
  if (card.modelId !== draft.modelId || card.tenantId !== draft.tenantId || card.auc <= 0.5) {
    return err({
      code: "INVALID_MODEL_CARD",
      message: "ModelCard must match draft identity and have AUC > 0.5",
    });
  }
  return ok({
    stage: "Validated",
    modelId: draft.modelId,
    tenantId: draft.tenantId,
    modelCard: card,
  });
}

export function promoteToShadow(validated: ValidatedModel): ShadowModel {
  return {
    stage: "Shadow",
    modelId: validated.modelId,
    tenantId: validated.tenantId,
    modelCard: validated.modelCard,
  };
}

export function promoteToCanary(
  shadow: ShadowModel,
  evidence: ShadowEvidence,
  trafficPercent: number,
): Result<CanaryModel, TransitionError> {
  if (evidence.p99LatencyMs >= 50.0 || evidence.parityMaxDiff > 1e-5) {
    return err({
      code: "SHADOW_SLA_VIOLATED",
      message: "Shadow evidence failed p99 < 50ms or parity <= 1e-5",
    });
  }
  if (trafficPercent <= 0 || trafficPercent >= 100) {
    return err({
      code: "INVALID_CANARY_PERCENT",
      message: "Canary trafficPercent must be in (0, 100)",
    });
  }
  return ok({
    stage: "Canary",
    modelId: shadow.modelId,
    tenantId: shadow.tenantId,
    modelCard: shadow.modelCard,
    shadowEvidence: evidence,
    trafficPercent,
  });
}

export function promoteToProduction(canary: CanaryModel): ProductionModel {
  return {
    stage: "Production",
    modelId: canary.modelId,
    tenantId: canary.tenantId,
    modelCard: canary.modelCard,
    shadowEvidence: canary.shadowEvidence,
  };
}

export function rollbackModel(
  model: ShadowModel | CanaryModel | ProductionModel,
  reason: string,
): RolledBackModel {
  return {
    stage: "RolledBack",
    modelId: model.modelId,
    tenantId: model.tenantId,
    reason,
  };
}
