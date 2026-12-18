> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](SOLUTION.pt-BR.md) | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Architectural Solution — `aiplatform` (Case 01: Fintech XYZ)

## 1. Overview
An enterprise multi-tenant AI/ML, MLOps & productionization platform designed for the fictional company **XYZ** (*Financial Services, Fintech, Credit & Payments*), operating on a hybrid **Python (DOP + DOD)** + **TypeScript (TOP)** architecture with a **Local-First** focus for the POC and a **Docker Compose** blueprint for Cloud scale.

## 2. Mapping of the 5 Subproblems
1. **Training/Serving Skew:** Single declarative catalog (`feature_catalog.py`) shared between offline Polars `.rolling(...).over(["tenant_id", "entity_id"])` (`transformations/features.py`) and `OnlineFeatureStoreSoA` (`engine/feature_store_soa.py`).
2. **Governance & Deployment (`< 50 ms p99`):** Typed TypeScript state machine (`lifecycle.ts`: `Draft → Validated → Shadow → Canary → Production → RolledBack`), mandatory *Model Cards*, `HistGradientBoostingClassifier` → `ONNX` training loaded via verified bytes (`trainer.py` + `bootstrap.py` + `inference_ort.py`), and `shadow-canary-router.ts`.
3. **Regional Drift & Delayed Ground Truth:** Parallel Numba kernels (`drift_kernels.py`) computing **Population Stability Index (PSI)** and the **Kolmogorov-Smirnov (KS) Test** across the 12 Greater São Paulo (RMSP) zones, combined with short-term proxy metrics (`drift_prep.py`) and an automated rollback policy (`drift-rollback-policy.ts`).
4. **Multi-Tenant Control Plane for Internal Agents:** `ModelGateway` (FinOps + `deterministic_mock`), *Default-Deny* `MCP Gateway` (`AuthorizedToolCall` + `Zod`), `IsolatedContextManager`, `Guardrails` (linear anti-prompt-injection and post-NFKC PII/LGPD redaction), and exhaustive verification via `@ts-model-checker/core` (`verifySpec`, `transpileToTla`, `validateExecutionTrace`).
5. **Efficiency & Packaging:** Zero `pandas`, Polars Lazy/Parquet `zstd`, L3-cache-friendly SoA arrays (`12 MiB`), multi-stage `Dockerfile` (`uv` and `bun`), and [docker-compose.yml](../docker-compose.yml) for Cloud scaling.
