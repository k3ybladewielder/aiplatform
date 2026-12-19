> **语言 / Language / Idioma:** [English](RESULTS.md) | [Português (PT-BR)](RESULTS.pt-BR.md) | **简体中文 (ZH-CN)**

# 测试结果、指标解读与复现指南 —— `aiplatform`

> 本文档详细记录了 Local-First POC 测试与基准测试中的**全部实测数据**，包含基于 [BRAINSTORMING.md](../.docs/BRAINSTORMING.md) 中 **XYZ 真实业务体量（每月 2 亿笔交易）的规模推演**，并解释**每项指标的实际意义**、**测量方法**以及**从零复现全部结果的精确命令**。

---

## 1. 运行环境（基准测试硬件）

如 [MACHINE.md](../.docs/MACHINE.md) 所述：
* **处理器：** Intel Core i5-1235U（12 个逻辑线程；L2 缓存 `6.5 MiB`，L3 缓存 `12 MiB`）—— 无独立 GPU。
* **内存：** `15 GiB` 物理内存（常规使用下可用约 `~5–7 GiB`）。
* **运行时：** Python `3.10.12` (`uv`) · Bun `1.4.5` / Node `v22.23.2`。

---

## 2. 性能、内存与全量规模基准测试（`tests/bench_engine.py`）

### 2.1 实测结果（本地 POC + 每月 2 亿笔交易规模推演）

以下数据直接来自对 `tests/bench_engine.py` 的运行结果，测试对象为明确批次的 **5,000 笔同步交易**（`OnlineFeatureStoreSoA + OnnxWorker`）以及 **1,000,000 笔交易**的区域漂移监控（大圣保罗都会区 `12` 个区域），并与 XYZ 公司**每月 200,000,000 笔交易**的业务体量进行了对比：

| 基准测试项 | 测试交易量 | 指标 | 实测值 | 目标 / 参考基线 | 状态 |
| :--- | ---: | :--- | ---: | ---: | :---: |
| **SoA 特征查询 + ONNX (CPU)** | `5.000` | 延迟 `p50`（中位数） | **`0.060 ms`** | — | — |
| **SoA 特征查询 + ONNX (CPU)** | `5.000` | 延迟 `p95` | **`0.115 ms`** | — | — |
| **SoA 特征查询 + ONNX (CPU)** | `5.000` | 延迟 `p99`（尾延迟） | **`0.160 ms`** | `<= 10.0 ms`（worker）/ `< 50.0 ms`（端到端） | 通过 |
| **SoA 特征查询 + ONNX (CPU)** | `5.000` | 单 worker 吞吐量（*throughput*） | **`13.895 req/s`** | `385,8 req/s`（2 亿/月 的 5× 峰值） | 通过（`36,0×` 余量） |
| **Numba 漂移监控 (12 线程)** | `1.000.000` | 总耗时（RMSP `12` 区域） | **`28.297 ms`** | — | — |
| **Numba 漂移监控 (12 线程)** | `1.000.000` | 聚合吞吐量（*throughput*） | **`35.338.922 ev/s`** | 处理 2 亿事件仅需 **`5,66 s`** | 通过 |
| **进程内存占用** | 完整进程 | 内存峰值（`Peak RSS`） | **`335.3 MiB`** | `<= 5.5 GiB`（本地上限） | 通过 |

### 2.2 XYZ 真实全量规模推演（`每月 2 亿笔交易`）
根据 [BRAINSTORMING.md](../.docs/BRAINSTORMING.md)，XYZ 全国业务每月处理 **200,000,000 笔交易**。在列出具体算式之前，先说明模拟中每个输入数值的含义与来源：

* **`200,000,000` 笔交易/月：** XYZ 每月涵盖银行卡授权、Pix、Boleto、信贷审批与清算的总交易量。
* **`2,592,000 s`（30 天一个月的总秒数）：** 由 `30 天 × 24 小时/天 × 60 分钟/小时 × 60 秒/分钟 = 30 × 86,400 s = 2,592,000 s` 计算得出。
* **`5×` 峰值倍率：** 用于刻画高并发时段（如午间高峰、发薪日、Black Friday 大促）相对 24/7 均匀均值的突发流量倍数。
* **`13,895 req/s`（实测单 worker 吞吐）：** 在 `bench_engine.py` 中对 `OnlineFeatureStoreSoA + OnnxWorker` 连续执行 `5,000` 次预测直接测得的单 CPU worker 推理速率。
* **`35,338,922 事件/秒`（实测漂移监控吞吐）：** 在 `bench_engine.py` 中用 12 线程 Numba（`compute_zone_psi_numba`）在 `28.297 ms` 内扫描 RMSP `12` 个区域 `1,000,000` 条事件测得的聚合速率。

基于上述数值的逐步计算：
* **30 天连续平均速率：** `200,000,000 / 2,592,000 s = 77.1605 ≈ 77.2 笔交易/秒`。
* **预估峰值速率（未舍入均值 × 5）：** `77.1605 × 5 = 385.802 ≈ 385.8 笔交易/秒`。
* **Python 引擎实测能力（单本地 worker `13,895 req/s`）：** `13,895 / 385.802 = 36.02 ≈ 36.0×` —— 在纯模型 CPU 计算层面即可支撑全量 5× 峰值的 `36.0×`（在云端生产环境中部署多副本是为了**高可用冗余、网络隔离与多可用区容灾**，而非受限于 SoA/ONNX 引擎本身）。
* **漂移监控能力（`35,338,922 事件/秒`）：** `200,000,000 / 35,338,922 = 5.659 ≈ 5.66 秒` —— 在 12 线程 CPU 上计算**整月 2 亿笔交易**的 PSI 数值仅需 `5.66 秒`。

#### 这些结果在真实生产环境中是否可行？
**简短结论：纯 CPU 计算架构在生产中完全可行，但不能以单进程内存方式直接上线。** 原因如下：

* **真实生产中可行的部分（算力与成本）：**
  * `0.160 ms p99`（`13,895 req/s`）与 2 亿事件 `5.66 秒` 的漂移算力证明，面对 `385.8 req/s` 的 5× 峰值，**模型推理与统计漂移核函数本身并不是瓶颈**。真实规模的金融科技企业完全可以用**纯 CPU 云实例**运行表格型反欺诈/信贷模型，而无需为闲置 GPU 付费。
* **无法照搬上线的部分（为何单进程无法直接服务全国流量）：**
  1. **HTTP 并发排队延迟（`0.160 ms` vs. `147.10 ms`）：** `13,895 req/s` 测的是 Python 进程内顺序调用；一旦通过真实 HTTP 并发访问（`load_http_bench.ts`，`c=20` 压向单个 `uvicorn` 进程），连接排队会把 `p99` 拉升到 **`147.10 ms`**（击穿 `50 ms` SLA）。
  2. **内存特征状态不可共享且易失：** `OnlineFeatureStoreSoA` 适合单进程内 `50,000` 个模拟实体，**无法**在多副本间共享 `6,500 万` 客户状态或抗容器重启。生产环境必须接入**托管 Redis**（增加约 `1–2 ms` RTT）以保证无状态副本间状态一致。
  3. **真实网络跳数与多可用区高可用：** 真实 POS/结账请求还会叠加负载均衡、TLS 与 VPC 网络耗时（`5–15 ms`）及 Control Plane 校验（`2–5 ms`）；同时为了容忍单机或单可用区故障，至少需要跨可用区部署 **2–3+ 个副本**。
  4. **2 亿行漂移数据的对象存储 I/O：** `5.66 秒` 仅统计**纯内存数值计算**；从 S3/GCS/ADLS 读取 2 亿行 Parquet 需要数分钟 I/O，工程上应拆分为按小时或按天的增量微批调度。
* **工程结论：** 只要搭配**负载均衡后的纯 CPU 无状态水平副本 + 托管共享 Redis + 增量对象存储批处理**（详见 [HOW-SCALE-TO-CLOUD.zh-CN.md](./HOW-SCALE-TO-CLOUD.zh-CN.md)），该架构在真实生产环境中**高度可行且极具性价比**。

### 2.3 这些数字在实际工程中意味着什么？
* **什么是 `p50`、`p95` 和 `p99`？**
  * `p50 = 0.060 ms`：这 `5,000` 次预测中有一半在 **60 微秒**以内完成。
  * `p99 = 0.160 ms`：**`5,000` 次预测中的 99%** 在 **160 微秒**以内完成。
  * **工程意义：** Python worker 在总 SLA `50 ms` 中的预算是 `<= 10 ms`。实测节省超过 `98%` 的预算时间，为网络传输、HTTP 序列化以及 TypeScript Control Plane 留出了极其充裕的余量。
* **为什么 `Peak RSS = 335.3 MiB` 非常安全？**
  * **避免笔记本触发 Swap 分页或 OOM Killer：** 一旦进程耗尽笔记本约 `5–7 GiB` 的可用内存，Linux 就会把数据换页到 `2.0 GiB` 磁盘 Swap（导致 `p99` 延迟暴涨数个数量级），甚至触发 **OOM Killer** 直接强杀进程。即便同时加载完整 ML/数据栈（`Polars`、`NumPy`、`Numba`、`scikit-learn`、`skl2onnx`、`ONNX Runtime`）和 `1,000,000` 条漂移记录，峰值也仅占 `335.3 MiB`（约可用内存的 6%），保留了 `> 94%` 的余量，完全杜绝 Swap 抖动。
  * **云端容器资源可控：** 由于热路径缓冲区全部预分配（`_in_buf`、`_out_buf`），内存不会随请求数线性膨胀，在 `512 MiB – 1 GiB` 的轻量云容器中也能稳定运行，避免高并发下出现 **`OOMKilled`（`exit 137`）** 重启。

#### 2.3 节的延迟与内存指标在真实生产中是否可行？
**简短结论：作为单副本计算与容器资源画像完全可行；但如果指望单进程在内存中扛住 6,500 万实体或在公网端到端跑出 `0.160 ms`，则不可行。**

* **真实生产中可行的部分：**
  * **在 `10 ms` worker 预算中节省超过 `98%`（`0.160 ms p99`）**，为 VPC 内网、Control Plane 校验以及 Redis 特征读取留出了满足 `< 50 ms` 总 SLA 的真实空间。
  * **单 worker `~335 MiB RSS`** 证明无状态 Python 推理副本可以轻松装入 **`512 MiB – 1 GiB` 的轻量纯 CPU 容器**（ECS Fargate / Cloud Run / Azure Container Apps），让水平自动扩缩容成本极低。
* **无法照搬上线的部分（及原因）：**
  1. **内存态 `0.160 ms p99` 不等于真实端到端 `p99`：** 真实请求会叠加负载均衡/TLS（`5–15 ms`）、Control Plane（`2–8 ms`）、Redis RTT（`1–2 ms`）、HTTP 序列化以及并发排队（`bun run demo` 单次本地 HTTP 为 `8.55 ms`；单 worker `c=20` 下升至 `147.10 ms`）。
  2. **`335.3 MiB RSS` 对应 `50,000` 个模拟实体，而非 `6,500 万` 客户：** 把 6,500 万客户的滑动窗口全部放在 Python 内存中既塞不进 `512 MiB` 容器，也无法在多副本间同步。生产环境中必须**把在线特征迁出至共享 Redis**，并**将百万行级 Numba 漂移扫描拆入独立批处理任务**，从而让在线推理副本保持轻量与无状态。
  3. **自动扩容时的预热（Warmup）要求：** `bench_engine.py` 在计时前先跑了 `100` 次预热；云端新拉起的副本必须通过带预热的 *readiness probe* 后再接入真实结账流量，避免冷启动拉高 `p99`。

### 2.4 测量方法（`bench_engine.py`）
1. 在 `3,000` 条合成样本上训练 `HistGradientBoostingClassifier`，并通过 `skl2onnx` 导出为 `model.onnx`（`zipmap=False`，`ir_version=10`）。
2. 向 `OnlineFeatureStoreSoA` 填充 `1,000` 个实体，并执行 `100` 次预热请求（*warmup*）以稳定缓存与 JIT。
3. 使用 `time.perf_counter()` 对 **`5,000` 次连续调用** `store.get_features(...)` + `worker.predict_one(...)` 进行计时，计算 `p50`、`p95`、`p99` 与吞吐量（`req/s`）。
4. 预热 Numba JIT，并在分布于 `12` 个区域的 **`1,000,000` 条记录**上测量 `compute_zone_psi_numba`，计算 `events/s` 与针对 `200,000,000` 笔交易的推演耗时。
5. 通过 `resource.getrusage(resource.RUSAGE_SELF).ru_maxrss` 读取进程常驻内存峰值。

> *透明性说明：* 该基准测试衡量的是 Python 内存核心（`SoA + ONNX Runtime`）。在通过 HTTP 进行的真实端到端调用（`Control Plane TS → FastAPI Python`）中，`bun run demo` 实测单笔交易的本地/冷启动 HTTP 延迟为 **`8.55 ms`** —— 依然远低于 `50 ms p99` 的目标。

---

## 3. 年度合成数据集（`.data/silver/events.parquet`）

系统生成了覆盖 **365 天**、分布在**大圣保罗都会区（12 个区域）**的 **600,000 条事件**，以 `zstd` 压缩的 Parquet 格式落盘，并通过 **DuckDB** 完成校验（`cli.py generate`）：

| Tenant（租户） | 生成事件数 | 平均交易额（`amount_brl`） | 正样本率（`label == 1`） | 延迟标签规则（*Delayed Ground Truth*） |
| :--- | ---: | ---: | ---: | :--- |
| **`payments_fraud`** | `390.594` | `R$ 105,00` | `2,83%` | 拒付（*Chargeback*）/ MED 在 `7–14` 天后确认 |
| **`credit_risk`** | `149.391` | `R$ 105,30` | `4,68%` | 违约（*default*）在 `30–90` 天后成熟确认 |
| **`internal_ops_agent`** | `60.015` | `R$ 105,12` | `0,98%` | 内部对账事件（`0` 天） |

---

## 4. 静态检查、覆盖率、安全审计（SAST）、变异测试与 HTTP 压测

| 检查维度 | 工具 / 测试套件 | 验证范围 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **Python 代码规范与圈复杂度** | `ruff check src tests` | PEP8、import 规范及**圈复杂度（`C901 <= 10`）** | **All checks passed** |
| **Python 类型检查** | `mypy src tests` (`--strict`) | 29 个 Python 源文件的严格类型契约 | **Success: no issues found in 29 source files** |
| **Python DOP 架构纯度** | `lint-imports` | 验证 `domain/` 与 `transformations/` 不引入 `effects/` 或 `pandas`（`48` 个文件，`100` 条依赖） | **Contracts: 2 kept, 0 broken** |
| **Python SAST 与死代码** | `bandit -r src/` · `vulture src/` | OWASP/SQLi 漏洞与未使用的死代码 | **0 issues Bandit · 0 dead code** |
| **Python 覆盖率与单元测试** | `pytest --cov=src --cov-branch` | 11 个测试（Silver 层、多租户特征一致性、Skew 影响、ONNX、漂移、`prediction.schema.json` 回归、CLI/SoA、安全加固） | **11 passed · 84.43% branch coverage**（`domain/*` 为 `100%`，`inference_ort.py` >=80%） |
| **Python 变异测试** | `mutmut` | 向 `transformations/validation.py` 注入代码变异体 | **8/9 mutantes mortos (88.9%)**（8/9 变异体被击杀） |
| **TypeScript 类型检查** | `tsc --noEmit` (`strict: true`) | FSM *Branded Types*、RBAC `AuthorizedToolCall`、`resolveJsonModule` | **0 个错误** |
| **TypeScript 覆盖率与 TOP** | `vitest run --coverage` (`v8`) | 4 个文件中的 13 个测试（`fast-check`、`@ts-model-checker/core` BFS RBAC、E2E 路由、抗 ReDoS/NFKC） | **4 个文件，13 tests passed · 92.52% stmts / 82.85% branch**（`src/domain/lifecycle.ts` 与 `src/orchestration/` 均 `100%`） |
| **全面安全审计（Full Audit）** | `/security-audit` (`run-3` → `run-4`) | 6 阶段对抗性审计 + PR #5 后复审 | **剩余 0 个已确认漏洞** |
| **HTTP 并发压测** | `bun run load` (`load_http_bench.ts`) | `400` 次端到端请求，并发度 `20`（`Control Plane TS → 1 个 FastAPI worker`） | **`438.7 req/s`**（`> 385,8 req/s` 5× 峰值），`p50=33.42ms`，`p99=147.10ms`（单 Python 进程 —— 说明生产环境需要多副本） |

---

## 5. 如何分步复现全部结果

如需包含 Swagger UI、`curl` 与端到端演示的完整步骤指南，请参阅 [HOW-TO-TEST.zh-CN.md](./HOW-TO-TEST.zh-CN.md)。核心命令汇总如下：

```bash
# 终端 1 (Python)
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml generate --events 600000
ruff check src tests && mypy src tests && lint-imports && pytest -q
python tests/bench_engine.py
aiplatform-ml serve --host 127.0.0.1 --port 8000

# 终端 2 (TypeScript)
cd cases/aiplatform/services/control-plane
bun run typecheck && bun run test
bun run demo
```
