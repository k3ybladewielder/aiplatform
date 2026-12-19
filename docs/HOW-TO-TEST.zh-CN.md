> **语言 / Language / Idioma:** [English](HOW-TO-TEST.md) | [Português (PT-BR)](HOW-TO-TEST.pt-BR.md) | **简体中文 (ZH-CN)**

# 完整测试指南 —— `aiplatform`（从零开始分步操作）

> 本指南专为此前从未接触过本项目的人员编写。按顺序执行以下步骤，你将完成**生成仿真数据、运行全部代码自动化检查、通过浏览器（Swagger UI）测试 API，以及跑通完整端到端业务旅程**。

---

## 0. 认识项目的两个终端服务

平台包含两个独立的服务，位于 `cases/aiplatform/services/` 目录下：
* **`ml-engine` (Python)：** 负责生成数据、训练 `.onnx` 模型、计算特征（*features*）以及检测数据漂移（*drift*）。
* **`control-plane` (TypeScript)：** 负责权限规则（RBAC）、模型生命周期治理、LGPD 数据脱敏与流量路由。

每次执行 Python 相关命令前，请先激活虚拟环境（`.venv`）。

---

## 1. 生成 XYZ 公司的合成数据集（60 万笔交易 / 1 年）

打开一个终端并执行：

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml generate --events 600000
```

**这一步测试了什么？**
* 生成分布在**大圣保罗都会区（`12` 个区域）**、跨越 **365 天**的 `600,000` 笔仿真交易，并以 **Parquet (`zstd`)** 格式保存到 `../../.data/bronze/` 与 `../../.data/silver/`。
* 运行结束时会自动执行 **DuckDB** 查询，并在屏幕上打印 3 个租户（`payments_fraud`、`credit_risk`、`internal_ops_agent`）的总事件数、平均交易额与正样本率。

---

## 2. 运行自动化测试与代码审计

### 2.1 Python 部分（`services/ml-engine`）
在同一个终端（已激活 `.venv`）中运行：

```bash
ruff check src tests
mypy src tests
lint-imports
bandit -r src/ -q
vulture src/ --min-confidence=80
NUMBA_DISABLE_JIT=1 pytest --cov=src --cov-branch --cov-fail-under=80 -v
```

**每条命令分别验证什么？**
* `ruff check`：检查代码格式、最佳实践及**圈复杂度（`C901 <= 10`）**。输出应为 `All checks passed!`。
* `mypy`：检查所有文件的严格类型注解。输出应为 `Success: no issues found`。
* `lint-imports`：确保纯业务逻辑层（`domain/` 与 `transformations/`）**没有**引入磁盘/网络 I/O 代码（`effects/`）或 `pandas`。输出应为 `Contracts: 2 kept, 0 broken`。
* `bandit -r src/`：静态安全扫描器（SAST），排查 SQL 注入、硬编码密钥或不安全函数。应返回零告警。
* `vulture src/`：检测死代码、未使用的导入或无用函数。
* `pytest --cov=src --cov-branch --cov-fail-under=80`：要求**分支覆盖率（`if`/`else`）至少达到 80%**，并执行全部 **11 个真实测试**（含 `prediction.schema.json` 契约回归与安全加固测试）：
  * **阶段 1（`test_phase1_silver.py`）：** 生成数十批随机交易数据，证明不存在重复事件或非法日期。
  * **阶段 2（`test_phase2_parity.py`）：** 证明在线与离线 *Feature Store* 在多租户和多实体下计算出**一致的数值**（`1e-4` 以内），并验证注入 *skew* 会导致模型质量（AUC）大幅下降。
  * **阶段 3（`test_phase3_onnx.py`）：** 训练模型、转换为 `.onnx`，并验证单次推理耗时 `< 10 ms`。
  * **阶段 4（`test_phase4_drift.py`）：** 仅在东区与 ABC 区注入欺诈冲击，证明漂移检测器仅在这些区域告警，其余 10 个区域无误报。
  * **契约与安全（`test_contract_and_coverage.py`）：** 校验 SoA 边界、跨租户隔离、符号链接/路径穿越拦截，以及无 TOCTOU 竞态的 Parquet/ONNX 读取逻辑。

### 2.2 TypeScript 部分（`services/control-plane`）
在终端中运行：

```bash
cd cases/aiplatform/services/control-plane
bun run typecheck
bun run test:cov
```

**每条命令分别验证什么？**
* `bun run typecheck`：在代码编译层面确保无人能够跳过部署阶段（`Draft → Validated → Shadow → Canary → Production`）或在无 RBAC 权限的情况下调用工具。
* `bun run test:cov`：运行 4 个测试文件中的 **13 个测试**，要求 *statements、branches、functions* 和 *lines* 的 **V8 覆盖率均 >= 80%**：
  * `lifecycle.canary.test.ts`：测试状态晋级、确定性 *Canary* 路由，以及延迟超过 `50 ms` 时的自动回滚。
  * `gateway.security.test.ts`：测试 *prompt injection* 拦截、CPF/CNPJ/Pix/银行卡号脱敏（LGPD）、线性时间抗 ReDoS + NFKC 规范化校验、跨租户会话隔离以及 FinOps 余额永不为负的不变量。
  * `contracts.top.test.ts`：使用 **`@ts-model-checker/core`** 在数学上穷举 RBAC 的所有可能状态，证明运营分析师绝无法审批信贷额度 —— **无需手工构建虚拟用户**。
  * `e2e.routing.test.ts`：校验与 `contracts/prediction.schema.json` 的同步性，并测试 Control Plane 的所有端点（`/health`、`/predict`、`/agent/chat`、`/agent/tool`、`404`）。

### 2.3 进阶测试（HTTP 并发压测与变异测试）
* **HTTP 并发负载测试（`load_http_bench.ts`）：** 在 `ml-engine`（`8000` 端口）和 `control-plane`（`3000` 端口）同时运行时，以 `20` 并发发送 `400` 个请求：
  ```bash
  cd cases/aiplatform/services/control-plane
  bun run load
  ```
  *（可选：如需使用 `k6` 以恒定 `386 req/s` 持续压测 30 秒，请运行 `k6 run tests/load_k6.js`。）*
* **变异测试（`mutmut`）：** 向纯核心逻辑注入语法缺陷，验证测试断言的捕获力度：
  ```bash
  cd cases/aiplatform/services/ml-engine
  source .venv/bin/activate
  mutmut run --paths-to-mutate=src/aiplatform_ml/transformations/validation.py --runner="python -m pytest -x -q tests/test_contract_and_coverage.py"
  mutmut results
  ```
* **测试影响分析 — TIA（仅针对改动代码运行相关测试）：**
  ```bash
  # Python（基于 AST 反向依赖图对比 origin/main）
  cd cases/aiplatform/services/ml-engine && source .venv/bin/activate
  NUMBA_DISABLE_JIT=1 python scripts/run_tia.py --base origin/main

  # TypeScript（利用 Vitest 模块图对比 origin/main）
  cd cases/aiplatform/services/control-plane
  bun run test:tia
  ```
  *为什么使用 TIA？* 在 PR 和本地快速迭代中，TIA 会自动跳过未受影响的套件（例如仅修改 `docs/` 时跳过 Python 测试），同时保留传递依赖追踪；若 `contracts/prediction.schema.json` 或依赖清单变更，则自动回退为全量测试。

---

## 3. 运行速度与内存基准测试

测量 ONNX 引擎与并行漂移计算的真实性能：

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
python tests/bench_engine.py
```

输出将包含：
* `ONLINE_SAMPLES=5000`：展示 `p50`、`p95`、`p99`（毫秒）及每秒请求数（`rps`）。
* `DRIFT_SAMPLES=1000000`：展示在 12 个区域上计算 `1,000,000` 笔交易 PSI 的耗时（毫秒）。
* `XYZ_200M_MO`：与**每月 2 亿笔交易**业务规模的对比推演。
* `PEAK_RSS_MB`：进程实际使用的峰值物理内存（RAM）。

---

## 4. 通过浏览器 Swagger UI 测试（实时 Python API）

**第 1 步：** 在一个终端中启动 Python 服务：
```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml serve --host 127.0.0.1 --port 8000
```
*（首次启动时会自动训练并将 `.onnx` 文件导出至 `.data/registry/`。）*

**第 2 步：** 在浏览器中打开：**`http://127.0.0.1:8000/docs`**

**第 3 步 —— 测试合法预测请求：**
1. 点击 **`POST /predict`** → **`Try it out`** 按钮。
2. 在请求体中粘贴下方 JSON，然后点击 **`Execute`**：
   ```json
   {
     "request_id": "teste-001",
     "tenant_id": "payments_fraud",
     "entity_id": 42,
     "zone_id": 0,
     "timestamp_epoch_ms": 1735689600000,
     "features": [1.0, 2.5, 1.8]
   }
   ```
3. 你将看到 **`200 OK`** 响应，以及由 `.onnx` 模型计算出的位于 `0.0` 到 `1.0` 之间的风险 `score`。

**第 4 步 —— 测试契约拦截（预期返回 `422` 错误）：**
* 将 `"zone_id": 0` 改为 `"zone_id": 99`（超出 `0..11` 区域范围），或将 `"tenant_id"` 改为 `"internal_ops_agent"`，然后点击 **`Execute`**。API 会立即以 **`422 Unprocessable Entity`** 拒绝请求。

---

## 5. 测试完整端到端业务旅程（`Control Plane` + `ML Engine`）

保持 **终端 1** 中的 `aiplatform-ml serve` 继续运行，新开一个 **终端 2**：

```bash
cd cases/aiplatform/services/control-plane
bun run demo
```

你将在终端中实时看到：
1. **`[1] Lifecycle FSM`：** 从 `Draft → Production` 的流转、*Canary* 路由，以及向 Python 服务发起的真实 HTTP 调用（`worker_http=true`），并显示风险 *score* 与毫秒级延迟。
2. **`[2] Training/Serving Skew 实验`：** 当传入 `-1.0`（模拟空值填充错误）时，对比正常 *score* 与失真 *score* 的差异。
3. **`[3] 区域漂移监控`：** 模拟东区（`zoneId=1`，`PSI = 0.41`）发生分布冲击并触发**自动回滚**（`RolledBack`）。
4. **`[4] 内部运营助手（`internal_ops_agent`）：**
   * 工具 `get_merchant_settlement` → **允许（PERMITIDA）**。
   * 工具 `approve_credit_limit` → **拦截（`RBAC_DENIED`）**。
   * 读取其他租户会话 → **拦截（`CROSS_TENANT_CONTEXT_DENIED`）**。
   * CPF 与 Pix 邮箱 → **脱敏（`[REDACTED_CPF]`、`[REDACTED_PIX_EMAIL]`）**。
   * *Prompt injection* 尝试 → **拦截（`PROMPT_INJECTION_DETECTED`）**。

### 附加内容：通过 `curl` 直接测试 Control Plane HTTP 服务
如果你想直接启动 Control Plane 作为 HTTP 服务器（监听 `3000` 端口并与 `8000` 端口的 Python 服务通信），在 **终端 2** 中运行：
```bash
cd cases/aiplatform/services/control-plane
AGENT_AUTH_TOKENS_JSON='{"dev-ops-token":{"tenantId":"internal_ops_agent","role":"ops_analyst"}}' bun run start
```
然后在 **终端 3** 中直接测试各个接口：
```bash
# 经由 Control Plane (TS) -> ML Worker (Python ONNX) 发起预测
curl -s -X POST http://127.0.0.1:3000/predict \
  -H "content-type: application/json" \
  -d '{"request_id":"r1","tenant_id":"payments_fraud","entity_id":10,"zone_id":1,"timestamp_epoch_ms":1735689600000,"features":[1.2,3.0,2.1]}'

# 具备 LGPD 脱敏保护的内部智能体对话（需要 Bearer Token）
curl -s -X POST http://127.0.0.1:3000/agent/chat \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"prompt":"Checar CPF 123.456.789-00"}'

# 触发 RBAC Default-Deny 拦截的越权调用（返回 HTTP 403）
curl -i -s -X POST http://127.0.0.1:3000/agent/tool \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"tool":"approve_credit_limit","args":{"customerId":1,"limitBrl":5000}}'
```
