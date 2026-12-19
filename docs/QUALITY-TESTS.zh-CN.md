> **语言 / Language / Idioma:** [English](QUALITY-TESTS.md) | [Português (PT-BR)](QUALITY-TESTS.pt-BR.md) | **简体中文 (ZH-CN)**

# 测试目录、质量指标与结果解读 —— `aiplatform`

> **最近一次已验证运行时间：** `2026-12-18T19:50:54-03:00` · **环境：** Local-First POC（[MACHINE.md](../.docs/MACHINE.md)） · **执行命令指南：** [HOW-TO-TEST.zh-CN.md](./HOW-TO-TEST.zh-CN.md)。

本文档梳理了**所有原始测试以及新增测试**（基于 `quality-testing` 规范与 `run-3` → `run-4` 安全审计），解释**每项指标衡量什么**、**如何解读数值**，以及**实测结果的准确含义**。

---

## 1. 最近一次运行总览（`2026-12-18`）

| 类别 | 服务 | 工具 / 文件 | 已验证结果 | 目标 / 门禁 (Gate) |
| :--- | :--- | :--- | :--- | :---: |
| **代码规范与圈复杂度 (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 错误 |
| **严格类型检查** | Python | `mypy src tests` (`--strict`) | `29` 个文件中 **0 错误** | 0 错误 |
| **架构纯度 (DOP)** | Python | `lint-imports` | **2 条契约保持，0 条破坏**（`48` 个文件，`100` 条依赖） | 0 违规 |
| **SAST（静态安全扫描）** | Python | `bandit -r src/` | **0 漏洞** | 0 中/高危 |
| **死代码检测 (Dead Code)** | Python | `vulture src/ --min-confidence=80` | **0 处发现** | 0 |
| **单元测试 + 分支覆盖率** | Python | `pytest --cov=src --cov-branch` | **11 passed · `84.43%` branch coverage** | `>= 80%` |
| **变异测试** | Python | `mutmut` (`validation.py`) | **8/9 变异体被击杀（`88.9%`）** | `>= 70%` |
| **严格类型检查 (TOP)** | TypeScript | `tsc --noEmit` (`strict: true`) | **0 错误** | 0 错误 |
| **单元测试 + 覆盖率 (`v8`)** | TypeScript | `vitest run --coverage` | **4 个文件，13 passed · `92.52%` stmts / `82.85%` branch** | `>= 80%` |
| **形式化验证 (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`**（`RbacDefaultDeny` + `validateExecutionTrace`） | `PASSED` |
| **安全审计 (Full Audit)** | 双服务 + CI | `/security-audit` (`run-3` → `run-4`) | **剩余 0 个已确认漏洞** | 0 已确认漏洞 |
| **HTTP 并发压测** | TS → Python | `bun run load` (`load_http_bench.ts`) | **`438.7 req/s`**（`p50=33.42ms`, `p99=147.10ms`） | `>= 385,8 req/s` |
| **DOD/ONNX 核心基准测试** | Python | `tests/bench_engine.py` | **`0.160 ms p99`**（`13.895 req/s`）· `1M` 漂移：**`28.3 ms`** | `< 10 ms` worker |

---

## 2. 已实现的全部测试（各自验证什么）

### 2.1 阶段 1–5 的原始测试
1. **[test_phase1_silver.py](../services/ml-engine/tests/test_phase1_silver.py)（DOP 性质测试 —— `Hypothesis`）：** 生成数十批随机交易数据，证明 `bronze_to_silver` 始终遵循 `SILVER_EVENTS_SCHEMA`、按 `event_id` 去重，并保证 `day_of_year`（`1..365`）与 `hour_of_day`（`0..23`）合法。
2. **[test_phase2_parity.py](../services/ml-engine/tests/test_phase2_parity.py)（多租户在线/离线一致性 + *Skew* 影响实验）：** 使用 `Hypothesis`（`test_theorem2_online_offline_parity`）跨多个租户（`credit_risk`、`payments_fraud`、`tenant_c`）与多个实体证明 `OnlineFeatureStoreSoA` 与 `compute_offline_features_exact` 产生误差在 `1e-4`（`float32`）以内的相同向量；并通过 `test_skew_impact_experiment` 证明刻意注入特征偏移（*skew*）会使 `HistGradientBoostingClassifier` 的 AUC 下降超过 `0.10`。
3. **[test_phase3_onnx.py](../services/ml-engine/tests/test_phase3_onnx.py)（ONNX 导出 + CPU 延迟）：** 训练模型、通过 `skl2onnx` 导出为 `.onnx` 并生成 `model_card.json`，同时在 `OnnxWorker` 上实测 100 次真实推理确保 `p99 < 10 ms`。
4. **[test_phase4_drift.py](../services/ml-engine/tests/test_phase4_drift.py)（局部区域漂移 + 代理指标）：** 仅在东区（`zone=1`）和 ABC 区（`zone=6`）注入冲击，证明这两个区域触发 `PSI > 0.25` 且 `KS p-value < 0.01`，而其余 10 个区域保持稳定（`PSI < 0.10`）。
5. **[lifecycle.canary.test.ts](../services/control-plane/tests/lifecycle.canary.test.ts)（FSM 与 Canary 路由）：** 验证 `Draft → Validated → Shadow → Canary → Production` 晋级流转、`[0, 99]` 区间内的哈希稳定性（`fast-check`），以及当 `p99 >= 50 ms` 时的自动回滚（*rollback*）。
6. **[gateway.security.test.ts](../services/control-plane/tests/gateway.security.test.ts)（智能体安全、ReDoS 与 LGPD）：** 验证 *prompt injection* 拦截、CPF/CNPJ/Pix/银行卡号（含带标点前缀的 Pix 邮箱）脱敏、`PIX_EMAIL_REGEX` 的线性时间回溯防护、NFKC 规范化后的超限输入拦截（`> 4096`）、`IsolatedContextManager` 跨租户隔离、*Default-Deny* RBAC、FinOps 短路保护以及余额 `>= 0` 不变量（`fast-check`）。
7. **[contracts.top.test.ts](../services/control-plane/tests/contracts.top.test.ts)（`@ts-model-checker/core` 形式化验证）：** 对 `RbacDefaultDeny` 模型执行类似 TLA+ 的状态空间穷举搜索，生成 `.tla` 规范，并使用 `validateExecutionTrace()` 校验真实日志轨迹。

### 2.2 依据 `quality-testing` 与安全审计新增的测试
8. **[test_contract_and_coverage.py](../services/ml-engine/tests/test_contract_and_coverage.py)（契约回归 + 边界覆盖 + 安全加固）：** 验证 `PredictionRequest`（`Pydantic`）与 [prediction.schema.json](../contracts/prediction.schema.json) 保持 100% 同步，覆盖异常分支并证明以下安全修复有效：`OnlineFeatureStoreSoA` 与 `compute_offline_features_exact` 的边界限制及 `tenant_id` 隔离、`scan_parquet` 针对符号链接 TOCTOU 攻击的免疫能力、`generate_bronze_dataset` 对父路径符号链接的拦截，以及 `ensure_serving_workers` 对路径穿越/符号链接的拒绝和经校验字节流加载机制。
9. **[e2e.routing.test.ts](../services/control-plane/tests/e2e.routing.test.ts)（TS 跨端契约 + E2E HTTP）：** 验证 [prediction.schema.json](../contracts/prediction.schema.json) 与 TypeScript 端 `Zod` 的同步性（`zone_id=99` 返回 `400`），覆盖 `handleRequest` 的全部 HTTP 路由（`/health`、`/predict`、`/agent/chat`、`/agent/tool`、`404`）以及 `lifecycle.ts` 和 `drift-rollback-policy.ts` 中的所有拒绝分支。
10. **静态质量与安全分析：** 圈复杂度检查（`ruff C901 <= 10`）确保函数短小且易于充分测试；SAST（`bandit`）排查 Python 安全隐患（如 SQL 注入、`eval`、硬编码密钥）；Dead Code 检测（`vulture`）识别未使用的函数、变量或导入。
11. **变异测试（`mutmut`）：** 通过人为修改代码操作符（如 `==` → `!=`、`if A:` → `if not A:`）衡量测试套件是否真正能够捕获细微逻辑缺陷。
12. **HTTP 并发压测（[load_http_bench.ts](../services/control-plane/tests/load_http_bench.ts) 与 [load_k6.js](../services/control-plane/tests/load_k6.js)）：** 通过真实 HTTP 链路（`Control Plane TS → FastAPI Python`）发起并发批量请求（`concurrency=20`），测量网络排队下的表现。
13. **测试影响分析 — TIA（[run_tia.py](../services/ml-engine/scripts/run_tia.py)、[test_tia_runner.py](../services/ml-engine/tests/test_tia_runner.py) 与 `vitest --changed`）：** 在 Python 侧基于 AST 构建静态反向依赖图，在 TypeScript 侧利用 Vitest 原生 Git 变更图，使 PR 与本地迭代**仅运行受变更文件影响的测试**（当共享契约或清单文件变更时自动回退为全量测试）。
14. **CI 质量门禁（[quality-gate.yml](../.github/workflows/quality-gate.yml)）：** 自动化执行静态检查、SAST、死代码扫描、`pull_request` 阶段的选择性 TIA 测试，以及合入 `main` 时的全量 `>= 80%` 分支覆盖率校验。

---

## 3. 如何解读各项指标及实测结果

### 3.1 分支覆盖率（*Branch Coverage*）—— Python `84.43%` 与 TS `82.85%`
* **如何解读：** 不同于单纯的行覆盖率，*branch coverage* 衡量的是**每个 `if`/`else` 的两条路径**（正常路径**和**异常路径）是否均被测试到。低于 `80%` 通常意味着错误处理存在盲区。
* **结果含义：**
  * 在 TypeScript 侧，`src/domain/lifecycle.ts`、`src/domain/result.ts`、`src/gateway/mcp-gateway.ts` 和 `src/orchestration/` 均达到 **100%** —— 没有任何业务规则或回滚决策处于未测状态。
  * 在 Python 侧，核心模块（`domain/*`、`transformations/drift_prep.py`、`transformations/validation.py`）达到 **100%**，`feature_store_soa.py` 达到 **`94%`**；即使在 `io.py` 和 `bootstrap.py` 中加入了细粒度的 `O_NOFOLLOW`/TOCTOU 防护分支后，项目整体仍保持在 **`84.43%`**（高于 `80%` 的门禁目标）。

### 3.2 圈复杂度（`C901`）与 SAST（`bandit`）—— 修复后 `0` 告警
* **如何解读：** 每个 `if`/`for`/`and` 都会使圈复杂度（`CC`）加 `+1`。当函数复杂度超过 `10` 时，就很难被完整测试覆盖。`bandit` 则用于扫描危险编码模式（CWE）。
* **结果含义：**
  * `C901` 规则在实际检查中发现 `compute_zone_psi_numba` 和 `_verify_existing_artifact` 的 `CC` 均为 `12`；通过提取 `_fill_zone_hist` 与 `_verify_model_card_digest` 辅助函数，我们消除了重复逻辑并将全项目复杂度控制在 `CC <= 10`。
  * `bandit` 最初在 `cli.py` 的 DuckDB SQL 中检出 `B608`；将其改为参数化查询（`params=[str(silver_path)]`）后，彻底消除了 SQL 注入风险。

### 3.3 变异测试（`mutmut`）—— `8/9` 被击杀（`88.9%`）
* **如何解读：** 每次人为注入的语法改动称为一个*变异体*（mutant）。如果测试失败，说明变异体被**击杀**（好结果）；如果测试仍通过，则变异体**存活**（说明断言不够充分或属于等价变异体）。核心逻辑的门禁目标为 `>= 70%`。
* **结果含义：** `88.9%` 证实 `test_contract_and_coverage.py` 中的断言确实有效校验了 `validation.py` 的行为，并非流于表面的测试。

### 3.4 形式化验证（`@ts-model-checker/core`）—— `PASSED`
* **如何解读：** `PASSED` 表示广度优先搜索（BFS）已遍历规范中的**所有可达状态**，未发现任何违反不变量（`no_privilege_escalation`、`finops_non_negative`）的情况，且 `validateExecutionTrace()` 确认模拟日志序列完全符合形式化状态机。

### 3.5 内存核心（`0.160 ms p99`）vs. HTTP 并发压测（`438.7 req/s` 下 `147.10 ms p99`）
* **如何解读：**
  * `bench_engine.py` 仅测试纯内存数值计算（`13.895 req/s`，`p99 = 0.160 ms`）。
  * `load_http_bench.ts` 则是向**单个 Python `uvicorn` 进程**同时发送 `20` 个并发 HTTP 请求。
* **结果含义：**
  * 实测吞吐量（`438.7 req/s`）已经超过 XYZ 5× 峰值（`385,8 req/s`），**但**当 `20` 个并发请求在单个同步 worker 前排队时，尾延迟会从 `0.160 ms` 上升至 `147.10 ms`。
  * **工程结论：** 这一实测结果直接印证了为何部署到云端（[HOW-SCALE-TO-CLOUD.zh-CN.md](./HOW-SCALE-TO-CLOUD.zh-CN.md)）时要在负载均衡器后运行**多个 `ml-engine` 副本**：瓶颈并不在于 ONNX 模型推理本身，而在于单进程本地环境下的连接排队。

### 3.6 测试影响分析（TIA）—— 选择性执行与工程收益
* **工作原理：**
  * **Python（`services/ml-engine/scripts/run_tia.py`）：** 使用 Python `ast` 模块解析 `src/` 与 `tests/`，结合 `git diff` 构建传递性反向依赖图。修改 `engine/drift_kernels.py` 时仅运行 `test_phase4_drift.py`；仅修改 `docs/` 时直接跳过 `pytest`；修改共享契约或清单（`pyproject.toml`、`uv.lock`、`contracts/prediction.schema.json`）时自动触发全量覆盖率套件。
  * **TypeScript（`services/control-plane`）：** 执行 `vitest run --changed <baseRef> --passWithNoTests`，利用 Vitest 模块图跳过未受影响的测试。
* **核心工程收益：**
  * **极速反馈：** 局部代码修改无需重跑无关的 ONNX 训练或 `Hypothesis` 随机生成套件，大幅缩短本地与 PR 反馈周期。
  * **降低 CI 算力浪费：** 纯文档 PR 或单服务修改不会在未改动代码上空耗 Runner 资源。
  * **兼顾安全与无盲区：** 传递依赖图能捕获间接调用方（如修改 `domain/feature_catalog.py` 仍会触发 `test_phase2_parity.py` 与 `test_contract_and_coverage.py`），而 `main` 分支的 `push` 门禁依然强制执行完整的 `>= 80%` 分支覆盖率。
