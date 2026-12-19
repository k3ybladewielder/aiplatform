> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](HOW-TO-TEST.pt-BR.md) | [简体中文 (ZH-CN)](HOW-TO-TEST.zh-CN.md)

# Complete Testing Guide — `aiplatform` (Step-by-Step from Scratch)

> This guide was written for anyone new to the project. Following the steps below in order, you will **generate synthetic data, run all automated code checks, test the API in the browser (Swagger UI), and execute the full end-to-end journey**.

---

## 0. Understanding the Two Terminals in This Project

The platform has two independent services located under `cases/aiplatform/services/`:
* **`ml-engine` (Python):** generates data, trains `.onnx` models, computes features, and detects drift.
* **`control-plane` (TypeScript):** enforces access control (RBAC), model lifecycle governance, LGPD security, and routing.

Whenever running Python commands, activate the virtual environment (`.venv`) first.

---

## 1. Generate XYZ's Synthetic Dataset (600,000 transactions / 1 year)

Open a terminal and run:

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml generate --events 600000
```

**What does this test?**
* Creates `600,000` simulated transactions distributed across **365 days** in Greater São Paulo (`12` zones) and writes them in **Parquet (`zstd`)** format under `../../.data/bronze/` and `../../.data/silver/`.
* At the end, executes a **DuckDB** query and prints total events, average ticket, and positive label rate for each of the 3 tenants (`payments_fraud`, `credit_risk`, `internal_ops_agent`).

---

## 2. Run Automated Tests and Code Audits

### 2.1 Python Side (`services/ml-engine`)
In the same terminal (with `.venv` activated):

```bash
ruff check src tests
mypy src tests
lint-imports
bandit -r src/ -q
vulture src/ --min-confidence=80
NUMBA_DISABLE_JIT=1 pytest --cov=src --cov-branch --cov-fail-under=80 -v
```

**What does each command guarantee?**
* `ruff check`: checks formatting, best practices, and **cyclomatic complexity (`C901 <= 10`)**. Must report `All checks passed!`.
* `mypy`: verifies strict typing across all files. Must report `Success: no issues found`.
* `lint-imports`: guarantees that pure business layers (`domain/` and `transformations/`) **never** import disk/network code (`effects/`) or `pandas`. Must report `Contracts: 2 kept, 0 broken`.
* `bandit -r src/`: static security scanner (SAST) checking for SQL injection, secrets, or unsafe functions. Must return zero alerts.
* `vulture src/`: detects dead code, unused imports, or unused functions.
* `pytest --cov=src --cov-branch --cov-fail-under=80`: requires **at least 80% branch coverage (`if`/`else`)** and runs all **11 real tests** (including `prediction.schema.json` contract regression and security remediations):
  * **Phase 1 (`test_phase1_silver.py`):** generates dozens of random batches and proves there are no duplicates or invalid dates.
  * **Phase 2 (`test_phase2_parity.py`):** proves that the online and offline Feature Stores compute the **same value** (`1e-4`) across multiple tenants and entities, and demonstrates that injecting skew degrades model AUC.
  * **Phase 3 (`test_phase3_onnx.py`):** trains a model, converts it to `.onnx`, and verifies inference runs in `< 10 ms`.
  * **Phase 4 (`test_phase4_drift.py`):** injects a fraud shock only into East Zone and ABC and proves the detector flags drift only in those zones with zero false positives across the other 10.
  * **Contracts & Security (`test_contract_and_coverage.py`):** validates SoA bounds, cross-tenant isolation, symlink/traversal blocking, and TOCTOU-free reading of Parquet/ONNX files.

### 2.2 TypeScript Side (`services/control-plane`)
In the terminal:

```bash
cd cases/aiplatform/services/control-plane
bun run typecheck
bun run test:cov
```

**What does each command guarantee?**
* `bun run typecheck`: ensures nobody can skip deployment stages (`Draft → Validated → Shadow → Canary → Production`) or invoke tools without RBAC authorization in code.
* `bun run test:cov`: runs all **13 tests** across 4 files requiring **>= 80% V8 coverage** across *statements, branches, functions*, and *lines*:
  * `lifecycle.canary.test.ts`: tests promotions, deterministic *Canary* routing, and automatic rollback if latency exceeds `50 ms`.
  * `gateway.security.test.ts`: tests prompt-injection blocking, CPF/CNPJ/Pix/Card masking (LGPD), linear anti-ReDoS + post-NFKC protection, cross-tenant session isolation, and the invariant that FinOps balance never drops below zero.
  * `contracts.top.test.ts`: uses **`@ts-model-checker/core`** to mathematically explore every reachable RBAC state and prove that no operations analyst can approve credit limits — **without needing to craft dummy users**.
  * `e2e.routing.test.ts`: validates synchronization with `contracts/prediction.schema.json` and tests all Control Plane endpoints (`/health`, `/predict`, `/agent/chat`, `/agent/tool`, `404`).

### 2.3 Advanced Tests (Concurrent HTTP Load & Mutation Testing)
* **Concurrent HTTP load test (`load_http_bench.ts`):** with `ml-engine` (`8000`) and `control-plane` (`3000`) running, fires `400` requests at concurrency `20`:
  ```bash
  cd cases/aiplatform/services/control-plane
  bun run load
  ```
  *(Optional: to stress-test at a sustained `386 req/s` for 30s with `k6`, run `k6 run tests/load_k6.js`.)*
* **Mutation testing (`mutmut`):** injects synthetic faults into the pure core to measure assertion strength:
  ```bash
  cd cases/aiplatform/services/ml-engine
  source .venv/bin/activate
  mutmut run --paths-to-mutate=src/aiplatform_ml/transformations/validation.py --runner="python -m pytest -x -q tests/test_contract_and_coverage.py"
  mutmut results
  ```
* **Test Impact Analysis — TIA (Run tests only on changed code):**
  ```bash
  # Python (uses AST reverse-dependency graph vs origin/main)
  cd cases/aiplatform/services/ml-engine && source .venv/bin/activate
  NUMBA_DISABLE_JIT=1 python scripts/run_tia.py --base origin/main

  # TypeScript (uses Vitest module graph vs origin/main)
  cd cases/aiplatform/services/control-plane
  bun run test:tia
  ```
  *Why use TIA?* On PRs and fast local edits, TIA skips unaffected suites (e.g., skipping Python tests when only `docs/` change) while still triggering transitive dependents and falling back to the full suite if `contracts/prediction.schema.json` or dependency manifests change.

---

## 3. Run the Speed and Memory Benchmark

To measure the real speed of the ONNX engine and parallel drift computation:

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
python tests/bench_engine.py
```

It prints:
* `ONLINE_SAMPLES=5000` with `p50`, `p95`, `p99` (in milliseconds) and requests per second (`rps`).
* `DRIFT_SAMPLES=1000000` with runtime in ms to compute PSI across `1,000,000` transactions in all 12 zones.
* `XYZ_200M_MO` comparing against the **200 million/month** scale.
* `PEAK_RSS_MB` with the actual peak RAM consumed by the process.

---

## 4. Test in the Browser via Swagger UI (Live Python API)

**Step 1:** Start the Python server in a terminal:
```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml serve --host 127.0.0.1 --port 8000
```
*(On first startup, it automatically trains and exports `.onnx` artifacts to `.data/registry/`.)*

**Step 2:** Open in your browser: **`http://127.0.0.1:8000/docs`**

**Step 3 — Testing a valid prediction:**
1. Click **`POST /predict`** → **`Try it out`**.
2. Paste the JSON below into the request body and click **`Execute`**:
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
3. You will see **`200 OK`** with the risk `score` between `0.0` and `1.0` computed by the `.onnx` model.

**Step 4 — Testing contract enforcement (expected `422` error):**
* Change `"zone_id": 0` to `"zone_id": 99` (outside the `0..11` zones) or `"tenant_id": "internal_ops_agent"` and click **`Execute`**. The API immediately rejects it with **`422 Unprocessable Entity`**.

---

## 5. Test the Full End-to-End Journey (`Control Plane` + `ML Engine`)

With **Terminal 1** still running `aiplatform-ml serve`, open a **Terminal 2**:

```bash
cd cases/aiplatform/services/control-plane
bun run demo
```

You will see in real time in the terminal:
1. **`[1] Lifecycle FSM`:** promotion `Draft → Production`, *Canary* routing, and a real HTTP call to the Python server (`worker_http=true`) showing score and latency in ms.
2. **`[2] Training/Serving Skew Experiment`:** comparison between the clean score and the skewed score when sending `-1.0` (simulating a null-filling mismatch).
3. **`[3] Regional Drift Monitor`:** simulated shock in East Zone (`zoneId=1`, `PSI = 0.41`) triggering **automatic rollback** (`RolledBack`).
4. **`[4] Internal Agent (`internal_ops_agent`):**
   * Tool `get_merchant_settlement` → **ALLOWED**.
   * Tool `approve_credit_limit` → **BLOCKED (`RBAC_DENIED`)**.
   * Reading another tenant's session → **BLOCKED (`CROSS_TENANT_CONTEXT_DENIED`)**.
   * CPF and Pix email → **REDACTED (`[REDACTED_CPF]`, `[REDACTED_PIX_EMAIL]`)**.
   * Prompt-injection attempt → **BLOCKED (`PROMPT_INJECTION_DETECTED`)**.

### Bonus: Test the Control Plane HTTP Server via `curl`
If you want to launch the Control Plane itself as an HTTP server (on port `3000`, talking to Python on `8000`), run in **Terminal 2**:
```bash
cd cases/aiplatform/services/control-plane
AGENT_AUTH_TOKENS_JSON='{"dev-ops-token":{"tenantId":"internal_ops_agent","role":"ops_analyst"}}' bun run start
```
And in a **Terminal 3**, test the endpoints directly:
```bash
# Prediction routed through Control Plane (TS) -> ML Worker (Python ONNX)
curl -s -X POST http://127.0.0.1:3000/predict \
  -H "content-type: application/json" \
  -d '{"request_id":"r1","tenant_id":"payments_fraud","entity_id":10,"zone_id":1,"timestamp_epoch_ms":1735689600000,"features":[1.2,3.0,2.1]}'

# Internal agent with LGPD masking (requires Bearer token)
curl -s -X POST http://127.0.0.1:3000/agent/chat \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"prompt":"Checar CPF 123.456.789-00"}'

# Attempt blocked by Default-Deny RBAC (returns HTTP 403)
curl -i -s -X POST http://127.0.0.1:3000/agent/tool \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"tool":"approve_credit_limit","args":{"customerId":1,"limitBrl":5000}}'
```
