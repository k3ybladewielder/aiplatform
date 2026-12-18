> **Idioma / Language / 语言:** [English](SOLUTION.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Solução Arquitetural — `aiplatform` (Case 01: Fintech XYZ)

## 1. Visão Geral
Plataforma Corporativa de IA/ML, MLOps & Produtização Multi-Tenant desenhada para a empresa fictícia **XYZ** (*Serviços Financeiros, Fintech, Crédito & Pagamentos*), operando em arquitetura híbrida **Python (DOP + DOD)** + **TypeScript (TOP)** com foco **Local-First** na POC e blueprint **Docker Compose** para escala Cloud.

## 2. Mapeamento dos 5 Subproblemas
1. **Training/Serving Skew:** Catálogo declarativo único (`feature_catalog.py`) compartilhado entre Polars `.rolling(...).over(["tenant_id", "entity_id"])` offline (`transformations/features.py`) e `OnlineFeatureStoreSoA` (`engine/feature_store_soa.py`).
2. **Governança & Deploy (`< 50 ms p99`):** Máquina de estados tipada em TypeScript (`lifecycle.ts`: `Draft → Validated → Shadow → Canary → Production → RolledBack`), *Model Cards* obrigatórios, treino `HistGradientBoostingClassifier` → `ONNX` carregado via bytes verificados (`trainer.py` + `bootstrap.py` + `inference_ort.py`) e roteador `shadow-canary-router.ts`.
3. **Drift Regional & Rótulos Tardios:** Kernels Numba paralelos (`drift_kernels.py`) calculando **Population Stability Index (PSI)** e **Teste de Kolmogorov-Smirnov (KS)** nas 12 zonas da Grande São Paulo (RMSP), combinados a proxies de curto prazo (`drift_prep.py`) e política automática de rollback (`drift-rollback-policy.ts`).
4. **Control Plane Multi-Tenant para Agentes Internos:** `ModelGateway` (FinOps + `deterministic_mock`), `MCP Gateway` *Default-Deny* (`AuthorizedToolCall` + `Zod`), `IsolatedContextManager`, `Guardrails` (anti-*prompt injection* linear e PII/LGPD pós-NFKC) e prova exaustiva via `@ts-model-checker/core` (`verifySpec`, `transpileToTla`, `validateExecutionTrace`).
5. **Eficiência & Empacotamento:** Zero `pandas`, Polars Lazy/Parquet `zstd`, arrays SoA em cache L3 (`12 MiB`), `Dockerfile` multi-stage (`uv` e `bun`) e [docker-compose.yml](../docker-compose.yml) para escala Cloud.
