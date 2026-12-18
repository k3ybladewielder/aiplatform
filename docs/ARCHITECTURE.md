> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Platform Architecture — `aiplatform` (From Business to Hardware)

> This document explains the architecture of the **Artificial Intelligence (AI)** and **Machine Learning Operations (MLOps)** platform for the fictional company **XYZ** (a Payments, Credit, and Digital Account Fintech), moving from the highest-level business abstraction down to internal code, memory, and CPU details.

---

## Level 1 — Executive Overview: What Is the Platform and Who Uses It?

Imagine a Fintech with dozens of engineering teams (*squads*). Without a central platform, every team builds its own data scripts, model servers, and **Large Language Model (LLM)** integrations from scratch. That leads to slow delivery, silent production bugs, and security risks.

The `aiplatform` platform solves this by centralizing **three internal audiences (tenants)** on a shared, isolated infrastructure:

1. **`payments_fraud`:** decides in **milliseconds**, during a card or Pix payment, whether a transaction is legitimate or fraudulent.
2. **`credit_risk`:** evaluates credit underwriting and limits for individual (PF) and business (PJ) customers.
3. **`internal_ops_agent`:** assists back-office and reconciliation analysts in investigating settlements and opening disputes, under strict security rules so nobody can access unauthorized tools or data.

```mermaid
flowchart LR
    A["Payment / Credit\nInternal Analyst"] --> B["Control Plane\n(TypeScript)"]
    B -->|"Synchronous ML\n(Fraud / Credit)"| C["ML Engine\n(Python + ONNX)"]
    B -->|"Internal Agents\n(RBAC + Guardrails)"| D["Secure Gateways\n(MCP + Model)"]
    C --> E["In-Memory Feature Store\n(SoA)"]
    C --> F["Drift Monitor\n(12 RMSP Zones)"]
```

---

## Level 2 — Why Two Services? (`control-plane` in TypeScript + `ml-engine` in Python)

The platform is split into two services that communicate via explicit contracts (`contracts/prediction.schema.json`), each written in the language where it delivers the strongest guarantees:

| Service | Language | Core Responsibility | Why This Language? |
| :--- | :--- | :--- | :--- |
| **`services/control-plane`** | **TypeScript** (`strict: true`) | Entrypoint gateway, access rules (**Role-Based Access Control — RBAC**), deployment state machine (*Shadow/Canary/Rollback*), **LGPD** privacy guardrails, and agent gateways. | Strong type system that makes invalid states unrepresentable at compile time, plus a native ecosystem for APIs, JSON Schema (`Zod`), and formal verification (`@ts-model-checker/core`). |
| **`services/ml-engine`** | **Python 3.10** (`uv`) | Batch data generation/processing, feature engineering, model training (`scikit-learn`), **Open Neural Network Exchange (ONNX)** export, low-latency inference, and parallel drift computation. | Leading ecosystem for data and ML (**Polars**, **DuckDB**, **NumPy**, **Numba**, **ONNX Runtime**). |

### How Both Sides Prevent Communication Errors (*Schema Drift*)
Instead of each service inventing its own input rules, both adhere to the single contract [prediction.schema.json](../contracts/prediction.schema.json):
* **TypeScript** validates incoming payloads with `Zod`.
* **Python** validates at the `FastAPI` boundary (`effects/api.py`) with `Pydantic`.
* If a required field is missing or a `tenant_id` does not exist, the request is rejected before touching the model.

---

## Level 3 — Core Platform Flows (Sequence & State Diagrams)

### 3.1 Synchronous Prediction Flow (`< 50 ms p99`) with Split Latency Budget
When a payment or credit request occurs, it traverses the system within a strict time budget (**Service Level Agreement — SLA** of `p99 < 50 ms`, meaning 99% of requests respond in under 50 milliseconds):

```mermaid
sequenceDiagram
    autonumber
    participant App as "Client\n(Checkout/Credit)"
    participant CP as "Control Plane TS\n(<= 8 ms)"
    participant IPC as "Local IPC\n(<= 3 ms)"
    participant ML as "ML Worker Python\n(<= 10 ms)"
    participant FS as "Feature Store\n(SoA)"
    participant ORT as "ONNX Runtime\n(CPU)"

    App->>CP: POST /predict (tenant, entity, zone)
    CP->>CP: Hash-based Canary (request_id)
    CP->>IPC: Payload (prediction.schema.json)
    IPC->>ML: FastAPI (PredictionRequest)
    ML->>FS: get_features(entity_id, ts)
    FS-->>ML: float32 vector (24h / 7d)
    ML->>ORT: predict_one(float32 buffer)
    ORT-->>ML: Score [0.0 .. 1.0]
    ML-->>CP: PredictionResponse
    CP-->>App: Response (< 50 ms p99)
```

### 3.2 Governed Model Lifecycle (Preventing Unsafe Deployments)
A model never goes straight from a data scientist's notebook to real customers. In [lifecycle.ts](../services/control-plane/src/domain/lifecycle.ts), each stage is a distinct TypeScript type — it is **impossible to compile code** that skips stages:

```mermaid
stateDiagram-v2
    [*] --> Draft: Training complete
    Draft --> Validated: ModelCard (AUC > 0.5)
    Validated --> Shadow: Traffic mirroring
    Shadow --> Canary: p99 < 50ms & parity
    Canary --> Production: Approved
    Shadow --> RolledBack: Critical SLA / Drift
    Canary --> RolledBack: Critical SLA / Drift
    Production --> RolledBack: Critical SLA / Drift
```

### 3.3 Secure Internal Assistant Flow (`internal_ops_agent`)
Internal employees use assistants to query merchant settlements or open disputes. Security operates on a **Default-Deny** model (everything is forbidden by default unless explicitly authorized):

```mermaid
flowchart TD
    U["Internal Analyst\nsubmits prompt"] --> G["Guardrails\n(guardrails.ts)"]
    G -->|"Prompt Injection"| B1["Immediate\nblock"]
    G -->|"Clean text"| R["LGPD PII Redaction\n(CPF, CNPJ, Pix)"]
    R --> MG["Model Gateway\n(FinOps Balance >= 0)"]
    MG --> RBAC["RBAC Gate\n(rbac.ts)"]
    RBAC -->|"Unauthorized"| B2["Denied\n(RBAC_DENIED)"]
    RBAC -->|"AuthorizedToolCall"| MCP["MCP Gateway\n(Zod + Execute)"]
```

---

## Level 4 — Engineering Paradigms Inside the Codebase

To keep the code predictable, easy to test, and fast on modest hardware, we apply three complementary paradigms:

1. **Data-Oriented Programming (DOP) — In the Python data pipeline:**
   * **`domain/`**: holds only pure definitions (constants, schema contracts, `FeatureSpec`, `Result`). **Zero disk or network I/O.**
   * **`transformations/`**: pure functions that take data and return new data (`LazyFrame -> LazyFrame`), with no side effects (e.g., `bronze_to_silver` in [silver.py](../services/ml-engine/src/aiplatform_ml/transformations/silver.py), `compute_offline_features_exact` in [features.py](../services/ml-engine/src/aiplatform_ml/transformations/features.py)).
   * **`effects/`**: the only layer permitted to read/write Parquet files, query DuckDB, or expose HTTP APIs (`io.py`, `simulator_io.py`, `trainer.py`, `api.py`).
   * This separation is automatically enforced by `import-linter` (if anyone tries to import `effects` or `pandas` inside `domain/`, the build fails).

2. **Theorem-Oriented Programming (TOP) — In contracts and governance:**
   * Before implementing, we define invariants (e.g., *FinOps balance never goes negative*, *operations analysts never approve credit*, *online vector = offline vector within `1e-5`*).
   * In TypeScript, we use **capability tokens** (`AuthorizedToolCall`) and **formal model checking** via `@ts-model-checker/core` (`verifySpec`), which mathematically explores every reachable state of the RBAC protocol without relying on manually constructed dummy users, and audits logs via `validateExecutionTrace()`.

3. **Data-Oriented Design (DOD) — On the critical path (`engine/`):**
   * Unlike traditional object-oriented programming (many scattered objects on the heap), the `engine/` core organizes data as a **Structure of Arrays (SoA)**: compact, contiguous numeric vectors (`float32`, `int64`, `uint8`).

---

## Level 5 — Low-Level Layer: Memory, L3 Cache, and CPU

The project was tuned to run locally on the hardware described in [MACHINE.md](../.docs/MACHINE.md): **Intel Core i5-1235U** (12 threads, `12 MiB` L3 cache) and **`~5–7 GiB` of free RAM**, with no dedicated GPU.

* **Why we forbid `pandas`:** `pandas` creates heavy Python objects and implicit copies that multiply RAM usage. We use **Polars** (columnar Rust execution with lazy/streaming pipelines), **DuckDB**, and **`zstd`-compressed Parquet**.
* **Online Feature Store in SoA (`engine/feature_store_soa.py`):** stores numeric history in contiguous `float32`/`int64` matrices partitioned by `tenant_id` under a `threading.Lock`, returning safe buffer copies.
* **`ONNX Runtime` Inference (`engine/inference_ort.py`):** the `HistGradientBoostingClassifier` is compiled into a lightweight `.onnx` graph executed in C++ with a reusable input buffer (`intra_op_num_threads=2`), loaded directly from `SHA-256`-verified bytes.
* **Parallel Drift Monitor (`engine/drift_kernels.py`):** computes the **Population Stability Index (PSI)** across the **12 Greater São Paulo (RMSP) zones** using `@njit(parallel=True)` from **Numba** (compiled to native machine code across all 12 threads). The histograms for all 12 zones (`12 × 10 × float32 = 480 bytes`) fit entirely inside the CPU L1/L2/L3 cache, avoiding slow trips to main RAM.
