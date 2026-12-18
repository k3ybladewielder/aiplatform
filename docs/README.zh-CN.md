> **语言 / Language / Idioma:** [English](README.md) | [Português (PT-BR)](README.pt-BR.md) | **简体中文 (ZH-CN)**

# 企业级多租户 AI/ML、MLOps 与生产化平台（`aiplatform`）

面向多租户场景的企业级 **AI/ML、MLOps 与智能体控制平面（Agentic Control Plane）**，采用 **TypeScript（定理导向编程 TOP）** + **Python（面向数据编程 DOP 与面向数据设计 DOD）** 混合架构，默认以 **Local-First（本地优先）** 方式在概念验证（POC）中高效运行，并可平滑扩展至 **AWS、GCP 与 Azure** 云端架构。

---

## 1. 公司背景与真实业务规模

为在不泄露真实企业名称的前提下保留贴近真实的工程约束，本文将目标企业匿名为 **XYZ** —— 一家处于全国超大规模运营阶段的巴西**支付、信贷与数字账户金融科技公司（Fintech）**，其业务指标源自对金融科技行业岗位需求的实证分析：

* **每月 2 亿笔金融交易（200M/月）**：涵盖银行卡授权、Pix 即时支付、Boleto、信贷审批与清结算（常态约 `77.2 req/s`，5 倍业务峰值约 **`385.8 req/s`**）。
* **6,500 万个人客户（PF）**：接入数字账户与日常支付通道。
* **60 万商户与中小微企业（PJ）**：使用实体 POS 终端、线上收银台与应收账款提前兑付服务。
* **180 万台活跃 POS 终端及现场设备**。
* **覆盖巴西 2,000 座城市**：不同地区的收入结构、欺诈手段与违约特征差异显著。

---

## 2. 核心业务痛点

在缺乏统一企业级 ML 与智能体平台的情况下，数十个业务研发团队（**支付欺诈**、**信贷风控**、**内部运营与合规**）各自重复构建特征脚本、模型服务与大模型（LLM）接口，引发了**五大关键瓶颈**：

1. **训练/服务特征偏差（Training/Serving Skew）：** 离线临时 SQL 抽取与线上滑动窗口缓存及空值填充策略（`0.0`、` -1.0` 与 `NaN`）不一致，导致模型上线后准确率静默下降。
2. **治理缺失与上线周期漫长：** 新模型从 Notebook 到上线往往耗时数周甚至数月，缺少统一模型卡（Model Cards）、输入输出契约校验、影子流量（Shadow）、灰度发布（Canary）与自动回滚机制。
3. **区域漂移与延迟标签（Delayed Ground Truth）：** 支付拒付/Pix 争议（MED）需 **7–14+ 天**确认，信贷违约需 **30–90 天**才暴露，导致局部区域分布漂移在损失扩大数周后才被察觉。
4. **多租户内部智能体运行时碎片化：** 内部员工 AI 助手直接持有 LLM 密钥与后端接口访问权限，缺乏 **Default-Deny RBAC**、**FinOps 预算限制**与 **LGPD 敏感金融数据（PII）脱敏保护**。
5. **计算开销与 `< 50 ms p99` SLA 冲突：** 同步链路中使用笨重的 `pandas` 容器推高内存与延迟，威胁端到端 **`p99 < 50 ms`** 交易授权延迟预算。

---

## 3. 解决方案概览

平台在严格契约（`contracts/prediction.schema.json`）约束下通过两个解耦服务隔离三大内部租户 —— **`payments_fraud`**、**`credit_risk`** 与 **`internal_ops_agent`**：

* **控制平面（`services/control-plane` — TypeScript + Bun + Zod）：**
  * 通过类型安全状态机（**FSM**）强制执行模型生命周期流转（`Draft → Validated → Shadow → Canary → Production → RolledBack`）。
  * 实现 **Default-Deny RBAC**（私有 `Symbol` 能力令牌）、基于 `@ts-model-checker/core` 的**全状态空间 BFS 形式化验证与 TLA+ 转译**（无需手工构造测试用户即可穷尽证明权限边界）、按租户统计的 FinOps Token 预算、NFKC 提示词注入防护以及 **LGPD PII 自动脱敏**（CPF、CNPJ、银行卡号、Pix 邮箱）。
  * 协调 Shadow/Canary 流量路由以及基于漂移/SLA 的自动回滚门禁。
* **机器学习引擎（`services/ml-engine` — Python 3.10 + Polars + DuckDB + ONNX Runtime + Numba）：**
  * **统一特征存储（定理 2）：** 统一声明式目录（`feature_catalog.py`），驱动离线精确 Polars `.rolling().over()` 与线上缓存友好的 NumPy **SoA** 连续内存缓冲区（`OnlineFeatureStoreSoA`）。
  * **零 Pandas 高性能推理：** 训练 `HistGradientBoostingClassifier`，导出经 `SHA-256` 校验的 **ONNX** 计算图，并直接从已校验字节流加载至 `OnnxWorker`。
  * **区域漂移监测器：** 使用 Numba `@njit(parallel=True)` 并行计算 **PSI** 与 SciPy **KS** 检验，覆盖基于 **60 万条年度化事件**（Parquet `zstd` 存储）的**大圣保罗都市区（RMSP）12 个分区**。

### 辅助文档导航

| 文档 | 说明 |
| :--- | :--- |
| **[平台架构详解](ARCHITECTURE.zh-CN.md)** | 从高阶业务视角逐层深入至 L3 缓存内存布局、时序图与 FSM 状态机。 |
| **[方案映射总览](SOLUTION.zh-CN.md)** | 简明对照架构设计如何逐一解决 XYZ 的 5 大核心业务痛点。 |
| **[性能结果与复现指南](RESULTS.zh-CN.md)** | 延迟、吞吐、内存占用、`2 亿笔/月` 全量模拟测算以及完整复现步骤。 |
| **[测试实战指南](HOW-TO-TEST.zh-CN.md)** | 面向零基础读者的详细实操指南（自动化测试、Swagger UI 与 Control Plane 演示）。 |
| **[质量门禁与测试解读](QUALITY-TESTS.zh-CN.md)** | 涵盖属性测试（`Hypothesis`/`fast-check`）、TLA+、变异测试、SAST 与压测的全量目录。 |
| **[云端扩展迁移指南](HOW-SCALE-TO-CLOUD.zh-CN.md)** | 将本地优先 POC 平滑迁移至 **AWS**、**GCP** 与 **Azure** 托管服务的分步指南。 |

---

## 4. 核心性能指标与质量结果摘要

以下结果基于本地参考硬件（`Intel Core i5-1235U`、`12` 逻辑线程、无独立 GPU）实测并结合 **2 亿笔/月**真实人口规模推算（完整方法与复现细节请参阅 **[RESULTS.zh-CN.md](RESULTS.zh-CN.md)**）：

| 指标 | 实测结果 | 目标 / 全量业务基准 |
| :--- | ---: | :--- |
| **SoA + ONNX Worker 推理延迟（`p50` / `p99`）** | **`0.060 ms` / `0.160 ms`** | Worker 预算 `<= 10.0 ms`（端到端 SLA `< 50.0 ms`） |
| **单 Worker CPU 吞吐量** | **`13,895 req/s`** | 相对于 5 倍峰值 `385.8 req/s`（`200M/月`）拥有 **`36.0×` 余量** |
| **Numba 区域漂移监控（`100 万`事件，`12` 区）** | **`28.297 ms`（`35.34M ev/s`）** | 处理完整 **`2 亿笔/月`**全量事件仅需约 **`5.66 s`** |
| **端到端 HTTP 并发吞吐（`Control Plane → FastAPI`）** | **`438.7 req/s`**（`400` 请求，`c=20`） | 单 Python Worker 即超越 `385.8 req/s` 5 倍全国峰值 |
| **进程内存峰值（`Peak RSS`）** | **`335.3 MiB`** | 远低于本地 `~5–7 GiB` 可用内存上限 |
| **TypeScript 测试、覆盖率与安全审计** | **`13/13` 通过 · `92.52%` 语句 · `0` TS 错误** | 通过 BFS/TLA+ RBAC 形式化证明；复审剩余已确认漏洞为 `0` |
| **Python 测试、分支覆盖、变异与 SAST** | **`11/11` 通过 · `84.43%` 分支 · `8/9` 变异击杀** | `ruff C901<=10`、`mypy --strict`、`lint-imports`、`bandit` 全通过，`0` 漏洞 |

> **完整基准数据表、规模推算公式与分步复现命令：** 请查看 **[RESULTS.zh-CN.md](RESULTS.zh-CN.md)**。
