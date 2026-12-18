> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](README.pt-BR.md) | [简体中文 (ZH-CN)](README.zh-CN.md)

# Enterprise AI/ML, MLOps & Multi-Tenant Production Platform (`aiplatform`)

A production-oriented, multi-tenant **AI/ML, MLOps, and Agentic Control Plane** platform designed in a hybrid **TypeScript (Theorem-Oriented Programming)** + **Python (Data-Oriented Programming & Data-Oriented Design)** architecture, built **Local-First** and ready to scale to **AWS, GCP, and Azure**.

---

## 1. Company Context & Real-World Scale

To protect real-world business identity while keeping engineering constraints realistic, the target organization is anonymized as **XYZ** — a high-scale Brazilian **Payments, Credit, and Digital Account Fintech** derived from empirical analysis of engineering demand across the financial vertical:

* **200,000,000 financial transactions / month** (card authorizations, Pix, boletos, credit underwriting, and settlements — roughly `77.2 req/s` sustained and `385.8 req/s` at 5× peak load).
* **65,000,000 individual customers (PF)** connected to digital accounts and payment rails.
* **600,000 merchants / SMBs (PJ)** operating physical POS terminals, online checkout, and receivables anticipation.
* **1,800,000 active POS terminals and field devices**.
* **2,000 Brazilian cities** with sharply distinct income distributions, fraud vectors, and credit default patterns.

---

## 2. The Business Problem

Without a unified corporate ML & Agent platform, dozens of isolated squads (**Payments Fraud**, **Credit Risk**, **Internal Operations & Compliance**) duplicated pipelines, APIs, and LLM integrations, creating **five critical bottlenecks**:

1. **Training/Serving Skew:** Ad-hoc offline SQL scripts diverged from online rolling-window caches and null-filling rules (`0.0` vs. `-1.0` vs. `NaN`), causing silent accuracy drops in production.
2. **Slow Governance & Risky Deploys:** Models took weeks or months to leave notebooks without centralized Model Cards, JSON contracts, Shadow runs, Canary splits, or automated rollbacks.
3. **Regional Drift & Delayed Ground Truth:** Payment chargebacks/Pix MED disputes take **7–14+ days** and credit defaults take **30–90 days** to mature, leaving localized drift undetected for weeks.
4. **Fragmented Multi-Tenant Internal Agent Runtime:** Internal employee AI assistants held direct LLM keys and backend access without **Default-Deny RBAC**, **FinOps token budgets**, or **LGPD PII protection**.
5. **Compute Overhead vs. `< 50 ms p99` SLA:** Heavy `pandas`-based containers wasted memory and struggled to respect the strict end-to-end **`p99 < 50 ms`** synchronous authorization budget.

---

## 3. Solution Overview

The platform isolates three internal tenants — **`payments_fraud`**, **`credit_risk`**, and **`internal_ops_agent`** — across two strictly contracted services (`contracts/prediction.schema.json`):

* **Control Plane (`services/control-plane` — TypeScript + Bun + Zod):**
  * Enforces compile-time & runtime **Model Lifecycle FSM** (`Draft → Validated → Shadow → Canary → Production → RolledBack`).
  * Runs **Default-Deny RBAC** (`AuthorizedToolCall` capability symbols), **exhaustive BFS formal verification + TLA+ transpilation** via `@ts-model-checker/core` (proving RBAC without manually testing dummy accounts), FinOps per-tenant budgets, NFKC prompt-injection guardrails, and **LGPD PII redaction** (CPF, CNPJ, PAN, Pix email).
  * Coordinates Shadow/Canary routing and automated drift/SLA rollback gates.
* **ML Engine (`services/ml-engine` — Python 3.10 + Polars + DuckDB + ONNX Runtime + Numba):**
  * **Unified Feature Store (Theorem 2):** Declarative catalog (`feature_catalog.py`) shared between exact Polars `.rolling().over()` offline pipelines and cache-friendly NumPy **SoA** buffers (`OnlineFeatureStoreSoA`) with sub-millisecond lookups.
  * **Zero-Pandas Serving:** Trains `HistGradientBoostingClassifier`, exports SHA-256-verified **ONNX** graphs loaded directly from verified bytes into `OnnxWorker`.
  * **Regional Drift Monitor:** Numba `@njit(parallel=True)` **PSI** + SciPy **KS** segmented across the **12 Greater São Paulo (RMSP) zones** using statistically faithful **600,000 annualized events** in Parquet `zstd`.

### Auxiliary Documentation Map

| Document | Purpose |
| :--- | :--- |
| **[Architecture Guide](ARCHITECTURE.md)** | Multi-level breakdown from business view to L3 cache memory layouts, sequence diagrams, and FSMs. |
| **[Solution Summary](SOLUTION.md)** | Direct mapping of how each engineering decision solves the 5 XYZ pain points. |
| **[Results & Replication](RESULTS.md)** | Full latency, throughput, memory, population-scale (`200M/mo`) simulations, and quality metrics. |
| **[How to Test](HOW-TO-TEST.md)** | Step-by-step beginner-friendly guide covering tests, Swagger UI, and the live Control Plane demo. |
| **[Quality & Verification Catalog](QUALITY-TESTS.md)** | Complete inventory of unit, property (`Hypothesis` / `fast-check`), TLA+, mutation, SAST, and load gates. |
| **[How to Scale to Cloud](HOW-SCALE-TO-CLOUD.md)** | Concrete Local-First POC to **AWS**, **GCP**, and **Azure** production migration blueprints. |

---

## 4. Key Results & Metrics Summary

Measured on the local reference machine (`Intel Core i5-1235U`, `12` threads, no GPU) alongside **200M transactions/month** population modeling (see **[RESULTS.md](RESULTS.md)** for methodology and full replication steps):

| Metric | Observed Value | Target / Population Benchmark |
| :--- | ---: | :--- |
| **ONNX + SoA Worker Latency (`p50` / `p99`)** | **`0.060 ms` / `0.160 ms`** | Worker budget `<= 10.0 ms` (end-to-end SLA `< 50.0 ms`) |
| **Single-Worker CPU Throughput** | **`13,895 req/s`** | **`36.0×` headroom** over `385.8 req/s` (`5×` peak of `200M/mo`) |
| **Numba Regional Drift Monitor (`1M` events, `12` zones)** | **`28.297 ms` (`35.34M ev/s`)** | Entire **`200M/mo`** population processed in **`~5.66 s`** |
| **End-to-End HTTP Concurrency (`Control Plane → FastAPI`)** | **`438.7 req/s`** (`400` reqs, `c=20`) | Exceeds `385.8 req/s` 5× national peak on a single local worker |
| **Process Memory Footprint (`Peak RSS`)** | **`335.3 MiB`** | Well within `~5–7 GiB` local ceiling |
| **TypeScript Quality, Coverage & Security** | **`13/13` tests · `92.52%` stmts · `0` TS errors** | Formal BFS/TLA+ RBAC verification passed; `0` audit vulns |
| **Python Quality, Coverage, Mutation & Security** | **`11/11` tests · `84.43%` branch · `8/9` mutants** | `ruff C901<=10`, `mypy --strict`, `lint-imports`, `bandit`, `0` audit vulns |

> **Full benchmark tables, population math, and step-by-step replication:** read **[RESULTS.md](RESULTS.md)**.
