> **语言 / Language / Idioma:** [English](SOLUTION.md) | [Português (PT-BR)](SOLUTION.pt-BR.md) | **简体中文 (ZH-CN)**

# 架构解决方案 —— `aiplatform`（案例 01：Fintech XYZ）

## 1. 概述
面向虚构公司 **XYZ**（*金融服务、金融科技、信贷与支付*）设计的企业级多租户 AI/ML、MLOps 与模型产品化平台。平台采用 **Python (DOP + DOD)** + **TypeScript (TOP)** 混合架构，在 POC 阶段聚焦 **Local-First（本地优先）**，并提供面向云端扩展的 **Docker Compose** 蓝图。

## 2. 五大子问题与解决方案映射
1. **Training/Serving Skew（训练/服务特征偏移）：** 通过唯一声明式特征目录（`feature_catalog.py`），在离线 Polars `.rolling(...).over(["tenant_id", "entity_id"])`（`transformations/features.py`）与在线 `OnlineFeatureStoreSoA`（`engine/feature_store_soa.py`）之间共享一致的特征定义。
2. **模型治理与部署（`< 50 ms p99`）：** 基于 TypeScript 强类型状态机（`lifecycle.ts`：`Draft → Validated → Shadow → Canary → Production → RolledBack`）、强制 *Model Cards*、经哈希校验字节流加载的 `HistGradientBoostingClassifier` → `ONNX` 训练与推理链路（`trainer.py` + `bootstrap.py` + `inference_ort.py`），以及 `shadow-canary-router.ts` 流量路由器。
3. **区域漂移与延迟标签（*Delayed Ground Truth*）：** 通过并行 Numba 内核（`drift_kernels.py`）计算大圣保罗都会区（RMSP）12 个区域的 **群体稳定性指标（PSI）** 与 **Kolmogorov-Smirnov (KS) 检验**，结合短期代理指标（`drift_prep.py`）和自动回滚策略（`drift-rollback-policy.ts`）。
4. **内部智能体的多租户 Control Plane：** 包含 `ModelGateway`（FinOps 预算控制 + `deterministic_mock`）、*Default-Deny* 原则的 `MCP Gateway`（`AuthorizedToolCall` + `Zod`）、`IsolatedContextManager`、`Guardrails`（线性时间防 *prompt injection* 与 NFKC 规范化后的 PII/LGPD 脱敏），以及基于 `@ts-model-checker/core` 的穷举形式化验证（`verifySpec`、`transpileToTla`、`validateExecutionTrace`）。
5. **高效能与容器化打包：** 零 `pandas` 依赖、Polars Lazy + Parquet `zstd` 压缩、适配 L3 缓存（`12 MiB`）的 SoA 数组、多阶段 `Dockerfile`（`uv` 与 `bun`），以及用于云端扩展的 [docker-compose.yml](../docker-compose.yml)。
