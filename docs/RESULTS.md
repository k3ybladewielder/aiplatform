> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](RESULTS.pt-BR.md) | [简体中文 (ZH-CN)](RESULTS.zh-CN.md)

# Results, Interpretation, and Replication Guide — `aiplatform`

> This document details **all observed numbers** from the Local-First POC tests and benchmarks — including the **simulation for the real-world XYZ population scale (200 million transactions/month)** described in [BRAINSTORMING.md](../.docs/BRAINSTORMING.md) — explains **what each metric means in practice**, **how measurements were taken**, and **the exact commands to replicate everything from scratch**.

---

## 1. Execution Environment (Reference Hardware)

As documented in [MACHINE.md](../.docs/MACHINE.md):
* **Processor:** Intel Core i5-1235U (12 logical threads; `6.5 MiB` L2 cache, `12 MiB` L3 cache) — no dedicated GPU.
* **RAM:** `15 GiB` physical (`~5–7 GiB` available in typical usage).
* **Runtimes:** Python `3.10.12` (`uv`) · Bun `1.4.5` / Node `v22.23.2`.

---

## 2. Performance, Memory & Population Scale Benchmarks (`tests/bench_engine.py`)

### 2.1 Observed Results (Local POC + 200M/month Population Simulation)

The figures below were measured directly by running `tests/bench_engine.py` over explicit batches of **5,000 synchronous transactions** (`OnlineFeatureStoreSoA + OnnxWorker`) and **1,000,000 transactions** for the regional drift monitor (`12` Greater São Paulo zones), alongside capacity projections against XYZ's **200,000,000 transactions/month** volume:

| Benchmark | Transactions Tested | Metric | Observed Value | Target / Reference | Status |
| :--- | ---: | :--- | ---: | ---: | :---: |
| **Feature Lookup SoA + ONNX (CPU)** | `5,000` | `p50` latency (median) | **`0.060 ms`** | — | — |
| **Feature Lookup SoA + ONNX (CPU)** | `5,000` | `p95` latency | **`0.115 ms`** | — | — |
| **Feature Lookup SoA + ONNX (CPU)** | `5,000` | `p99` latency (tail) | **`0.160 ms`** | `<= 10.0 ms` (worker) / `< 50.0 ms` (total) | Passed |
| **Feature Lookup SoA + ONNX (CPU)** | `5,000` | Single-worker throughput | **`13,895 req/s`** | `385.8 req/s` (5× peak of 200M/month) | Passed (`36.0×` headroom) |
| **Numba Drift Monitor (12 threads)** | `1,000,000` | Total time (`12` RMSP zones) | **`28.297 ms`** | — | — |
| **Numba Drift Monitor (12 threads)** | `1,000,000` | Aggregate throughput | **`35,338,922 ev/s`** | **`5.66 s`** to process 200M events | Passed |
| **Process Memory Consumption** | Full process | Peak RAM (`Peak RSS`) | **`335.3 MiB`** | `<= 5.5 GiB` (local ceiling) | Passed |

### 2.2 Simulation for Real-World XYZ Population Volume (`200M transactions/month`)
According to [BRAINSTORMING.md](../.docs/BRAINSTORMING.md), XYZ's national operation processes **200,000,000 transactions/month**. Before running the capacity projections, here is what each input value in the simulation represents:

* **`200,000,000` transactions/month:** XYZ's total monthly transaction volume across card authorizations, Pix, boletos, credit underwriting, and settlements.
* **`2,592,000 s` (seconds in a 30-day month):** derived from `30 days × 24 hours/day × 60 minutes/hour × 60 seconds/minute = 30 × 86,400 s = 2,592,000 s`.
* **`5×` peak multiplier:** planning factor modeling burst traffic during high-concurrency windows (e.g., lunch rush, payday, Black Friday) relative to a flat 24/7 average.
* **`13,895 req/s` (measured worker throughput):** single-worker CPU inference rate observed in `bench_engine.py` over `5,000` sequential `OnlineFeatureStoreSoA + OnnxWorker` calls.
* **`35,338,922 events/s` (measured drift throughput):** parallel 12-thread Numba `compute_zone_psi_numba` rate observed in `bench_engine.py` when scanning `1,000,000` events in `28.297 ms` across the `12` RMSP zones.

Step-by-step calculations from these values:
* **Sustained average rate (30 days):** `200,000,000 / 2,592,000 s = 77.1605 ≈ 77.2 transactions/second`.
* **Estimated peak rate (5× unrounded average):** `77.1605 × 5 = 385.802 ≈ 385.8 transactions/second`.
* **Measured Python engine capacity (`13,895 req/s` on 1 local worker):** `13,895 / 385.802 = 36.02 ≈ 36.0×` the 5× peak of the entire population in pure model CPU compute (in cloud production, multiple replicas are deployed for **redundancy, network concurrency, and multi-zone isolation**, not due to a SoA/ONNX engine bottleneck).
* **Drift monitor capacity (`35,338,922 events/s`):** `200,000,000 / 35,338,922 = 5.659 ≈ 5.66 seconds` of numerical processing on a 12-thread CPU to compute PSI across all **200 million monthly transactions**.

#### Is This Viable in a Real-World Production Scenario?
**Short answer: Yes for the CPU-only compute architecture, No for running it as a single in-memory Python process.** Here is why:

* **What IS viable in real production (Compute & Cost):**
  * `0.160 ms p99` (`13,895 req/s`) and `5.66 s` for `200M` drift math evaluations prove that **model inference and statistical drift kernels are not the bottleneck** at `385.8 req/s` 5× peak. A real fintech at XYZ's scale can run tabular fraud/credit models on **CPU-only cloud instances** without paying for idle GPUs.
* **What is NOT viable as-is (and why a single worker fails in production):**
  1. **HTTP concurrency queueing (`0.160 ms` vs. `147.10 ms`):** `13,895 req/s` measures sequential in-process Python calls. Under real HTTP (`load_http_bench.ts`, `c=20` against 1 `uvicorn` worker), `p99` jumped to **`147.10 ms`** (above the `50 ms` SLA) because connections queue on one process.
  2. **Non-shared, non-durable feature RAM:** `OnlineFeatureStoreSoA` works for `50,000` simulated entities inside one process, **not** for `65M` customers across multiple replicas or restarts. Production requires **managed Redis** (`+1–2 ms` RTT) so all stateless replicas read consistent state.
  3. **Real-world network budget & Multi-AZ HA:** real POS/checkout calls add Load Balancer, TLS, and VPC hops (`5–15 ms`) plus Control Plane checks (`2–5 ms`), and surviving host/AZ failures requires **at least 2–3+ replicas across Availability Zones**.
  4. **Object-storage I/O for 200M drift rows:** `5.66 s` is **pure RAM compute**; reading `200M` Parquet rows from S3/GCS/ADLS takes minutes of I/O unless scheduled as incremental hourly/daily micro-batches.
* **Verdict:** the architecture is **production-viable and highly cost-effective** when deployed as **horizontal CPU-only stateless replicas + shared Redis + incremental Object Storage jobs** (see [HOW-SCALE-TO-CLOUD.md](./HOW-SCALE-TO-CLOUD.md)).

### 2.3 What Do These Numbers Mean in Practice?
* **What are `p50`, `p95`, and `p99`?**
  * `p50 = 0.060 ms`: half of the `5,000` predictions took at most **60 microseconds**.
  * `p99 = 0.160 ms`: **99% of the `5,000` predictions** completed within **160 microseconds**.
  * **Why it matters:** The Python worker budget is `<= 10 ms` inside the `50 ms` total SLA. Leaving over `98%` of that budget unused provides wide headroom for networking, HTTP serialization, and the TypeScript Control Plane.
* **Why is `Peak RSS = 335.3 MiB` safe?**
  * **No OS swapping or OOM kills on the laptop:** exceeding the laptop's `~5–7 GiB` free RAM forces Linux to page into the `2.0 GiB` swap file (spiking tail latency by orders of magnitude) or triggers the **OOM Killer** to terminate the process. Staying at `335.3 MiB` (~6% of free RAM) even with the entire ML/data stack (`Polars`, `NumPy`, `Numba`, `scikit-learn`, `skl2onnx`, `ONNX Runtime`) and `1,000,000` drift rows loaded leaves `> 94%` of RAM untouched—zero swap pressure.
  * **Predictable container sizing in production:** because buffers are pre-allocated (`_in_buf`, `_out_buf`) rather than growing per request, memory stays bounded instead of leaking or spiking under load—preventing **`OOMKilled` (`exit 137`)** evictions in lean `512 MiB – 1 GiB` cloud containers.

#### Are Section 2.3's Latency and Memory Numbers Viable in Real Production?
**Short answer: Yes as per-replica compute & container footprint targets, No if you expect 1 process to keep 65M entities in RAM or deliver `0.160 ms` over the internet.**

* **What IS viable in real production:**
  * **Leaving `98%+` of the `10 ms` worker budget unused (`0.160 ms p99`)** gives real-world headroom for VPC networking, Control Plane checks, and Redis feature reads inside the `< 50 ms` total SLA.
  * **`~335 MiB RSS` per worker** proves that a stateless Python inference replica fits cleanly into lean **`512 MiB – 1 GiB` CPU-only containers** (ECS Fargate / Cloud Run / Azure Container Apps), keeping horizontal autoscaling cheap.
* **What is NOT viable as-is (and why):**
  1. **In-memory `0.160 ms p99` is not end-to-end production `p99`:** real calls add Load Balancer/TLS (`5–15 ms`), Control Plane (`2–8 ms`), Redis RTT (`1–2 ms`), HTTP serialization, and concurrency queueing (`8.55 ms` on 1 local HTTP call in `bun run demo`; `147.10 ms` under `c=20` on 1 worker).
  2. **`335.3 MiB RSS` covers `50,000` simulated entities, not `65M` customers:** keeping `65M` customer rolling windows inside Python RAM does not fit a `512 MiB` container and cannot stay consistent across replicas. In production, **online feature state moves to shared Redis**, while **1M+ row Numba drift scans run in separate batch jobs**—keeping each serving replica stateless and lightweight.
  3. **Warmup requirement on autoscaling:** `bench_engine.py` warms caches with `100` calls before measuring; new production replicas must pass a warmup readiness probe before taking live checkout traffic to avoid cold-start `p99` spikes.

### 2.4 How It Was Measured (`bench_engine.py`)
1. Trains a `HistGradientBoostingClassifier` on `3,000` synthetic samples and exports to `model.onnx` via `skl2onnx` (`zipmap=False`, `ir_version=10`).
2. Populates `OnlineFeatureStoreSoA` with `1,000` entities and runs `100` warmup requests to stabilize caches and JIT.
3. Times **`5,000` sequential executions** of `store.get_features(...)` + `worker.predict_one(...)` using `time.perf_counter()`, computing `p50`, `p95`, `p99`, and throughput (`req/s`).
4. Warms up Numba JIT and benchmarks `compute_zone_psi_numba` over **`1,000,000` records** distributed across `12` zones, computing `events/s` and the projection for `200,000,000`.
5. Reads process peak resident memory via `resource.getrusage(resource.RUSAGE_SELF).ru_maxrss`.

> *Transparency note:* This benchmark measures the in-memory Python core (`SoA + ONNX Runtime`). In a real end-to-end HTTP call (`Control Plane TS → FastAPI Python`), running `bun run demo` measured **`8.55 ms`** for a single cold/local HTTP transaction — still well below the `50 ms p99` budget.

---

## 3. Annualized Synthetic Dataset (`.data/silver/events.parquet`)

**600,000 events** spread across **365 days** in **Greater São Paulo (12 zones)** were generated with `zstd` Parquet compression and validated via **DuckDB** (`cli.py generate`):

| Tenant | Generated Events | Average Ticket (`amount_brl`) | Positive Rate (`label == 1`) | Delayed Ground Truth Rule |
| :--- | ---: | ---: | ---: | :--- |
| **`payments_fraud`** | `390,594` | `R$ 105.00` | `2.83%` | Chargeback / MED confirmed in `7–14` days |
| **`credit_risk`** | `149,391` | `R$ 105.30` | `4.68%` | Default matured in `30–90` days |
| **`internal_ops_agent`** | `60,015` | `R$ 105.12` | `0.98%` | Internal reconciliation events (`0` days) |

---

## 4. Static Checks, Coverage, Security (SAST), Mutation & HTTP Load

| Layer | Tool / Suite | Verified Scope | Observed Result |
| :--- | :--- | :--- | :--- |
| **Python Quality & CC** | `ruff check src tests` | PEP8, imports, and **Cyclomatic Complexity (`C901 <= 10`)** | **All checks passed** |
| **Python Typing** | `mypy src tests` (`--strict`) | Strict contracts across 29 Python files | **Success: no issues found in 29 source files** |
| **Python DOP Architecture** | `lint-imports` | Proves `domain/` and `transformations/` never import `effects/` or `pandas` (`48` files, `100` dependencies) | **Contracts: 2 kept, 0 broken** |
| **Python SAST & Dead Code** | `bandit -r src/` · `vulture src/` | OWASP/SQLi vulnerabilities and unused code | **0 Bandit issues · 0 dead code** |
| **Python Coverage & Tests** | `pytest --cov=src --cov-branch` | 11 tests (Silver, Multi-Tenant Parity, Skew, ONNX, Drift, `prediction.schema.json` Regression, CLI/SoA, Security Remediations) | **11 passed · 84.43% branch coverage** (`100%` on `domain/*`, `inference_ort.py` >=80%) |
| **Python Mutation** | `mutmut` | Mutants injected into `transformations/validation.py` | **8/9 mutants killed (88.9%)** |
| **TypeScript Typing** | `tsc --noEmit` (`strict: true`) | FSM *Branded Types*, `AuthorizedToolCall` RBAC, `resolveJsonModule` | **0 errors** |
| **TypeScript Coverage & TOP** | `vitest run --coverage` (`v8`) | 13 tests across 4 files (`fast-check`, `@ts-model-checker/core` BFS RBAC, E2E routing, anti-ReDoS/NFKC) | **4 files, 13 tests passed · 92.52% stmts / 82.85% branch** (`100%` on `src/domain/lifecycle.ts` and `src/orchestration/`) |
| **Full Security Audit** | `/security-audit` (`run-3` → `run-4`) | 6-phase adversarial audit + post-PR #5 re-audit | **0 confirmed vulnerabilities remaining** |
| **Concurrent HTTP Load** | `bun run load` (`load_http_bench.ts`) | `400` end-to-end requests at concurrency `20` (`Control Plane TS → 1 FastAPI worker`) | **`438.7 req/s`** (`> 385.8 req/s` 5× peak), `p50=33.42ms`, `p99=147.10ms` (single Python process — justifies multiple replicas in production) |

---

## 5. How to Replicate Everything Step by Step

For the complete step-by-step guide (including Swagger UI, `curl`, and the end-to-end demo), see [HOW-TO-TEST.md](./HOW-TO-TEST.md). Command summary:

```bash
# Terminal 1 (Python)
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml generate --events 600000
ruff check src tests && mypy src tests && lint-imports && pytest -q
python tests/bench_engine.py
aiplatform-ml serve --host 127.0.0.1 --port 8000

# Terminal 2 (TypeScript)
cd cases/aiplatform/services/control-plane
bun run typecheck && bun run test
bun run demo
```
