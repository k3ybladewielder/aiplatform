> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](QUALITY-TESTS.pt-BR.md) | [简体中文 (ZH-CN)](QUALITY-TESTS.zh-CN.md)

# Test Catalog, Quality & Result Interpretation — `aiplatform`

> **Last verified run:** `2026-12-18T19:50:54-03:00` · **Environment:** Local-First POC ([MACHINE.md](../.docs/MACHINE.md)) · **Execution commands:** [HOW-TO-TEST.md](./HOW-TO-TEST.md).

This document catalogs **all original tests and newly added tests** (based on `quality-testing` and security audits `run-3` → `run-4`), explains **what each metric measures**, **how to interpret its values**, and **the exact meaning of the observed results**.

---

## 1. Latest Run Overview (`2026-12-18`)

| Category | Service | Tool / File | Verified Result | Target / Gate |
| :--- | :--- | :--- | :--- | :---: |
| **Lint & Complexity (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 errors |
| **Strict Typing** | Python | `mypy src tests` (`--strict`) | **0 errors** across `29` files | 0 errors |
| **Architectural Purity (DOP)** | Python | `lint-imports` | **2 contracts kept, 0 broken** (`48` files, `100` dependencies) | 0 violations |
| **SAST (Static Security)** | Python | `bandit -r src/` | **0 vulnerabilities** | 0 medium/high |
| **Dead Code** | Python | `vulture src/ --min-confidence=80` | **0 findings** | 0 |
| **Tests + Branch Coverage** | Python | `pytest --cov=src --cov-branch` | **11 passed · `84.43%` branch coverage** | `>= 80%` |
| **Mutation Testing** | Python | `mutmut` (`validation.py`) | **8/9 mutants killed (`88.9%`)** | `>= 70%` |
| **Strict Typing (TOP)** | TypeScript | `tsc --noEmit` (`strict: true`) | **0 errors** | 0 errors |
| **Tests + Coverage (`v8`)** | TypeScript | `vitest run --coverage` | **4 files, 13 passed · `92.52%` stmts / `82.85%` branch** | `>= 80%` |
| **Formal Verification (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`** (`RbacDefaultDeny` + `validateExecutionTrace`) | `PASSED` |
| **Security Audit (Full Audit)** | Both + CI | `/security-audit` (`run-3` → `run-4`) | **0 confirmed vulnerabilities remaining** | 0 confirmed |
| **Concurrent HTTP Load** | TS → Python | `bun run load` (`load_http_bench.ts`) | **`438.7 req/s`** (`p50=33.42ms`, `p99=147.10ms`) | `>= 385.8 req/s` |
| **DOD/ONNX Core Benchmark** | Python | `tests/bench_engine.py` | **`0.160 ms p99`** (`13,895 req/s`) · Drift `1M`: **`28.3 ms`** | `< 10 ms` worker |

---

## 2. All Implemented Tests (What Each One Does)

### 2.1 Original Phase 1–5 Tests
1. **[test_phase1_silver.py](../services/ml-engine/tests/test_phase1_silver.py) (DOP Properties — `Hypothesis`):** Generates dozens of random transaction batches and proves that `bronze_to_silver` always obeys `SILVER_EVENTS_SCHEMA`, deduplicates by `event_id`, and keeps `day_of_year` (`1..365`) and `hour_of_day` (`0..23`) valid.
2. **[test_phase2_parity.py](../services/ml-engine/tests/test_phase2_parity.py) (Multi-Tenant Online/Offline Parity + *Skew* Impact):** Uses `Hypothesis` (`test_theorem2_online_offline_parity`) across multiple tenants (`credit_risk`, `payments_fraud`, `tenant_c`) and entities to prove that `OnlineFeatureStoreSoA` and `compute_offline_features_exact` produce the same vector within `1e-4` (`float32`), while `test_skew_impact_experiment` proves that injecting deliberate skew drops `HistGradientBoostingClassifier` AUC by more than `0.10`.
3. **[test_phase3_onnx.py](../services/ml-engine/tests/test_phase3_onnx.py) (ONNX Export + CPU Latency):** Trains the model, exports to `.onnx` via `skl2onnx` + `model_card.json`, and measures 100 real inferences in `OnnxWorker`, asserting `p99 < 10 ms`.
4. **[test_phase4_drift.py](../services/ml-engine/tests/test_phase4_drift.py) (Localized Regional Drift + Proxies):** Injects shock solely into East Zone (`zone=1`) and ABC (`zone=6`), proving `PSI > 0.25` and `KS p-value < 0.01` in those zones while all other 10 remain stable (`PSI < 0.10`).
5. **[lifecycle.canary.test.ts](../services/control-plane/tests/lifecycle.canary.test.ts) (FSM & Canary Routing):** Validates promotion `Draft → Validated → Shadow → Canary → Production`, hash stability in `[0, 99]` (`fast-check`), and automatic rollback when `p99 >= 50 ms`.
6. **[gateway.security.test.ts](../services/control-plane/tests/gateway.security.test.ts) (Agentic Security, ReDoS & LGPD):** Validates prompt-injection blocking, CPF/CNPJ/Pix/PAN redaction (including Pix emails with prefixed punctuation), linear-time backtracking in `PIX_EMAIL_REGEX`, rejection of post-NFKC length overflow (`> 4096`), cross-tenant isolation in `IsolatedContextManager`, *Default-Deny* RBAC, FinOps short-circuiting, and balance `>= 0` (`fast-check`).
7. **[contracts.top.test.ts](../services/control-plane/tests/contracts.top.test.ts) (`@ts-model-checker/core` Formal Verification):** Runs exhaustive state-graph search (TLA+-style) on the `RbacDefaultDeny` model, emits `.tla`, and validates real logs with `validateExecutionTrace()`.

### 2.2 New Tests Added via `quality-testing` & Security Audit
8. **[test_contract_and_coverage.py](../services/ml-engine/tests/test_contract_and_coverage.py) (Contract Regression + Edge Coverage + Security):** Verifies that `PredictionRequest` (`Pydantic`) stays 100% synchronized with [prediction.schema.json](../contracts/prediction.schema.json), exercises error paths, and proves security remediations: bounds and `tenant_id` isolation in `OnlineFeatureStoreSoA` and `compute_offline_features_exact`, symlink TOCTOU immunity in `scan_parquet`, ancestor symlink blocking in `generate_bronze_dataset`, and traversal/symlink rejection + verified-byte loading in `ensure_serving_workers`.
9. **[e2e.routing.test.ts](../services/control-plane/tests/e2e.routing.test.ts) (Cross-Service TS Contract + HTTP E2E):** Validates synchronization of [prediction.schema.json](../contracts/prediction.schema.json) with TypeScript `Zod` (`400` for `zone_id=99`), exercises all HTTP routes of `handleRequest` (`/health`, `/predict`, `/agent/chat`, `/agent/tool`, `404`), and covers every rejection branch in `lifecycle.ts` and `drift-rollback-policy.ts`.
10. **Static Quality & Security Analysis:** Cyclomatic complexity (`ruff C901 <= 10`) keeping functions short and testable; SAST (`bandit`) scanning Python for vulnerabilities (e.g., SQL injection, `eval`, hardcoded secrets); and Dead Code (`vulture`) detecting unused functions, variables, or imports.
11. **Mutation Testing (`mutmut`):** Perturbs code operators (`==` → `!=`, `if A:` → `if not A:`) to verify whether tests genuinely catch subtle defects.
12. **Concurrent HTTP Load ([load_http_bench.ts](../services/control-plane/tests/load_http_bench.ts) & [load_k6.js](../services/control-plane/tests/load_k6.js)):** Fires concurrent batches (`concurrency=20`) over real HTTP (`Control Plane TS → FastAPI Python`) to measure behavior under network queuing.
13. **Test Impact Analysis — TIA ([run_tia.py](../services/ml-engine/scripts/run_tia.py), [test_tia_runner.py](../services/ml-engine/tests/test_tia_runner.py), & `vitest --changed`):** Builds a static AST reverse-dependency graph in Python and uses Vitest's native Git diff graph in TypeScript so pull requests and local iterations run **only the tests impacted by changed files** (falling back to the full suite automatically if shared contracts or manifests change).
14. **CI Quality Gate ([quality-gate.yml](../.github/workflows/quality-gate.yml)):** Automates static checks, SAST, dead code detection, TIA selective test runs on `pull_request`, and full `>= 80%` branch coverage on `push` to `main`.

---

## 3. How to Interpret Each Metric and the Observed Results

### 3.1 Branch Coverage — `84.43%` (Python) and `82.85%` (TS)
* **How to interpret:** Unlike basic line coverage, *branch coverage* measures whether **both sides of every `if`/`else`** (happy path **and** error path) were tested. Below `80%` signals blind spots in error handling.
* **What the results mean:**
  * In TypeScript, `src/domain/lifecycle.ts`, `src/domain/result.ts`, `src/gateway/mcp-gateway.ts`, and `src/orchestration/` reached **100%** — no business rule or rollback decision went untested.
  * In Python, core modules (`domain/*`, `transformations/drift_prep.py`, `transformations/validation.py`) reached **100%** and `feature_store_soa.py` reached **`94%`**, keeping the project at **`84.43%`** (above the `80%` target) even after adding detailed `O_NOFOLLOW`/TOCTOU guards in `io.py` and `bootstrap.py`.

### 3.2 Cyclomatic Complexity (`C901`) & SAST (`bandit`) — `0` issues after fixes
* **How to interpret:** Each `if`/`for`/`and` adds `+1` to cyclomatic complexity (`CC`). Above `10`, a function becomes hard to test exhaustively. `bandit` flags dangerous patterns (CWEs).
* **What the results mean:**
  * Rule `C901` surfaced that `compute_zone_psi_numba` had `CC=12` and `_verify_existing_artifact` had `CC=12`; extracting `_fill_zone_hist` and `_verify_model_card_digest` eliminated duplication and brought the entire codebase to `CC <= 10`.
  * `bandit` originally flagged `B608` on DuckDB SQL in `cli.py`; replacing it with a parameterized query (`params=[str(silver_path)]`) eliminated the SQL injection risk.

### 3.3 Mutation Testing (`mutmut`) — `8/9` killed (`88.9%`)
* **How to interpret:** Each artificial code change is a *mutant*. If tests fail, the mutant is **killed** (good); if they pass, it **survived** (indicating a weak assertion or equivalent mutant). The target for critical logic is `>= 70%`.
* **What the results mean:** `88.9%` confirms that the assertions in `test_contract_and_coverage.py` genuinely validate `validation.py` behavior rather than acting as superficial tests.

### 3.4 Formal Verification (`@ts-model-checker/core`) — `PASSED`
* **How to interpret:** `PASSED` means breadth-first search (BFS) visited **every reachable state** of the specification without finding any violation of the invariants (`no_privilege_escalation`, `finops_non_negative`), and `validateExecutionTrace()` confirmed that the simulated log sequence conforms to the formal state machine.

### 3.5 In-Memory Core (`0.160 ms p99`) vs. Concurrent HTTP Load (`147.10 ms p99` at `438.7 req/s`)
* **How to interpret:**
  * `bench_engine.py` measures pure in-memory numerical computation (`13,895 req/s`, `p99 = 0.160 ms`).
  * `load_http_bench.ts` sends `20` concurrent HTTP requests to **1 single Python `uvicorn` process**.
* **What the results mean:**
  * Observed throughput (`438.7 req/s`) already exceeds XYZ's 5× population peak (`385.8 req/s`), **however** tail latency rises from `0.160 ms` to `147.10 ms` when `20` concurrent calls queue on a single synchronous worker.
  * **Engineering takeaway:** this result empirically proves why, when scaling to the cloud ([HOW-SCALE-TO-CLOUD.md](./HOW-SCALE-TO-CLOUD.md)), we run **multiple `ml-engine` replicas** behind a Load Balancer: the bottleneck is not the ONNX model, but connection queuing in a single local process.

### 3.6 Test Impact Analysis (TIA) — Selective Execution & Benefits
* **How it works:**
  * **Python (`services/ml-engine/scripts/run_tia.py`):** parses `src/` and `tests/` with Python's `ast` module to build a transitive reverse-dependency graph against `git diff`. Editing `engine/drift_kernels.py` runs only `test_phase4_drift.py`; editing `docs/` skips `pytest` entirely; editing shared manifests (`pyproject.toml`, `uv.lock`, `contracts/prediction.schema.json`) automatically triggers the full coverage suite.
  * **TypeScript (`services/control-plane`):** runs `vitest run --changed <baseRef> --passWithNoTests`, leveraging Vitest's module graph to skip unaffected test suites.
* **Key engineering benefits:**
  * **Faster developer and PR feedback:** localized edits finish verification in sub-second to a few seconds instead of re-running unrelated ONNX training or property-based generation suites.
  * **Lower CI compute waste:** documentation-only or single-service PRs do not burn runners on untouched code.
  * **Safety without blind spots:** transitive graph resolution catches indirect callers (e.g., changing `domain/feature_catalog.py` still triggers `test_phase2_parity.py` and `test_contract_and_coverage.py`), while `push` to `main` still enforces full `>= 80%` branch coverage.
