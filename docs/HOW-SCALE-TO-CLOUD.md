> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](HOW-SCALE-TO-CLOUD.pt-BR.md) | [简体中文 (ZH-CN)](HOW-SCALE-TO-CLOUD.zh-CN.md)

# How to Scale the POC to the Cloud (AWS, GCP, and Azure)

> This guide was written for readers with no prior cloud infrastructure experience. It shows **how to turn the project running on your laptop today (`Local-First`) into an enterprise cloud platform**, explaining **which services to use**, **why**, **when to migrate**, and **exactly what changes in code**.

---

## 1. Overview: From Your Laptop to the Cloud

In the **current POC (Local-First)**, everything runs as lightweight local processes on your machine to stay within memory limits (`~5–7 GiB` free):
* Local **Parquet** files on disk (`.data/`) act as the Data Lake.
* An in-memory Python **SoA** array (`OnlineFeatureStoreSoA`) stores recent features.
* Local files and local **MLflow** store trained models.
* Both the **Control Plane (TypeScript)** and the **ML Engine (Python)** run as local processes.

In **Cloud Production**, we cannot keep everything on a single machine: if the host restarts, in-memory state is lost; and when thousands of requests per second arrive (XYZ's 200M/month scale), a single server is not enough. That is why the blueprint in [docker-compose.yml](../docker-compose.yml) separates each responsibility into a specialized component:

```mermaid
flowchart TB
    LB["Load Balancer\nAPI Gateway"] --> CP["Control Plane\n(TypeScript)"]
    CP -->|"Inference\n(< 50 ms p99)"| ML["ML Engine\n(Python + ONNX)"]
    ML <-->|"Online features\n(< 2 ms)"| REDIS["Managed Redis\n(Cache)"]
    CP <-->|"RBAC, FinOps\n& Model Cards"| PG["Managed\nPostgreSQL"]
    ML <-->|".onnx models\n& Metrics"| MLF["MLflow Server\nObject Storage"]
    BATCH["Batch Jobs\n(Train / Drift)"] -->|"Parquet ZSTD"| LAKE["Data Lake\n(S3 / GCS / ADLS)"]
    CP & ML -->|"Latency & Drift"| OBS["Prometheus\n& Grafana"]
```

---

## 2. Service Mapping: Local POC vs. Docker Compose vs. AWS, GCP, and Azure

The table below maps every piece of [docker-compose.yml](../docker-compose.yml) to the official managed services of the three major cloud providers:

| Platform Role | Local POC (Current) | Docker Compose (Staging) | **AWS** (Amazon) | **GCP** (Google Cloud) | **Azure** (Microsoft) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Data Lake (Bronze / Silver / Gold)** | `.data/` folder (`.parquet`) | Local volume / MinIO | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. Online Feature Store (Low latency)** | `OnlineFeatureStoreSoA` (RAM) | `redis:7-alpine` | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. Relational Database (RBAC, FinOps Ledger, Registry)** | In-memory / local SQLite | `postgres:16-alpine` | **Amazon RDS for PostgreSQL** | **Cloud SQL for PostgreSQL** | **Azure Database for PostgreSQL** |
| **4. Application Containers (`ml-engine` + `control-plane`)** | Local processes (`uv` + `bun`) | Docker services | **AWS ECS (Fargate)** or **EKS** | **Google Cloud Run** or **GKE** | **Azure Container Apps** or **AKS** |
| **5. Container Image Registry** | Local build | Local build | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. Experiment Tracking & Model Registry** | `.data/registry/` + local MLflow | `mlflow` container | **MLflow on ECS + S3 + RDS** (or SageMaker Registry) | **MLflow on Cloud Run/GKE + GCS** (or Vertex AI Registry) | **MLflow on Container Apps/AKS** (or Azure ML Registry) |
| **7. Observability (`p99` Latency & Drift)** | Logs / `bench_engine.py` | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana** (or CloudWatch) | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **8. Batch Jobs (Generation/Features/Drift)** | `aiplatform-ml` CLI | Cron / Worker | **AWS Batch** or **ECS Scheduled Tasks** | **Cloud Run Jobs** or **Cloud Scheduler** | **Azure Container Apps Jobs** |

---

## 3. What Changes in Code? (Where to Swap Without Breaking Logic)

Thanks to the **DOP** architecture (`domain/`, `transformations/`, `effects/`), **you do NOT modify a single business rule, feature formula, Numba drift kernel, or RBAC policy when moving to the cloud**. You only swap the outer edge layer (`effects/`):

1. **Parquet Storage (`services/ml-engine/src/aiplatform_ml/effects/io.py`):**
   * *Today:* `scan_parquet(Path(".data/silver/events.parquet"))` reads from local SSD.
   * *In the Cloud:* pass a cloud URI (`s3://xyz-lake/silver/...`, `gs://xyz-lake/silver/...`, or `abfss://...`). **Polars** and **DuckDB** already support direct S3/GCS/Azure reads and writes via environment credentials (IAM Roles), preserving `zstd` compression.
2. **Online Feature Store (`engine/feature_store_soa.py` → adapter in `effects/`):**
   * *Today:* `OnlineFeatureStoreSoA` reads and writes arrays in worker RAM, isolated by `tenant_id`.
   * *In the Cloud:* with multiple server replicas running concurrently, state must be shared. We implement a `RedisFeatureStore` adapter in `effects/` that fetches precomputed vectors from **Redis** (`ElastiCache` / `Memorystore` / `Azure Cache`) using the exact same `get_features(entity_id, ts, tenant_id=...)` signature and `FeatureSpec` contract.
3. **Model Registry & Control Plane Database (`services/control-plane/src/effects/`):**
   * *Today:* `model_card.json` and `.onnx` live in `.data/registry/`, and FinOps budget/context live in memory.
   * *In the Cloud:* point `MLFLOW_TRACKING_URI` to the **MLflow** server backed by managed **PostgreSQL** + object bucket (S3/GCS/Blob), and persist session context + FinOps balances in **Redis** / **PostgreSQL**.
4. **Environment Variables & Secrets:**
   * Never hardcode passwords in source code. Use **AWS Secrets Manager**, **GCP Secret Manager**, or **Azure Key Vault** injected as environment variables (`POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `AGENT_AUTH_TOKENS_JSON`, `ML_WORKER_URL`).

---

## 4. Generic Step-by-Step (From Zero to Deploy on Any Cloud)

Before choosing AWS, GCP, or Azure, the preparation workflow is identical:

1. **Test the full stack locally via Docker Compose (optional on a machine with >= 16 GiB free or a Staging VM):**
   ```bash
   cd cases/aiplatform
   docker compose up --build
   ```
2. **Provision the 3 foundational managed stateful resources:**
   * Create the **Object Bucket** (for `.parquet` and `.onnx`).
   * Provision managed **PostgreSQL** (inside a private network/VPC).
   * Provision managed **Redis** (in the same region/zone as containers to keep latency `< 2 ms`).
3. **Publish both Docker images (`services/ml-engine/Dockerfile` and `services/control-plane/Dockerfile`):**
   * Authenticate with your cloud container registry (`ECR` / `Artifact Registry` / `ACR`), run `docker build`, and `docker push`.
4. **Deploy Serverless Containers or Kubernetes:**
   * Deploy `ml-engine` (port `8000`) **privately** (reachable only over the internal network from `control-plane`).
   * Deploy `control-plane` (port `3000`) behind an **HTTPS Load Balancer**, setting `ML_WORKER_URL=http://ml-engine:8000`.
5. **Configure Autoscaling and Alerts:**
   * Autoscaling rule (`CPU > 60%` or `p99` latency `> 35 ms`).
   * **Grafana/Monitoring** alerts when `p99 >= 50 ms` or `PSI >= 0.25`.

---

## 5. Provider-Specific Guides (When to Use Each Option)

### 5.1 Amazon Web Services (AWS) — Most Common Enterprise Standard in Brazil
* **When to choose:** Organizations already running on AWS (`sa-east-1`, São Paulo) requiring mature networking and banking compliance.
* **Recommended architecture:**
  * **Containers:** Start with **AWS ECS Fargate** (no Linux servers or Kubernetes cluster to manage; just specify CPU/RAM and the **Amazon ECR** image). Migrate to **Amazon EKS** (Kubernetes) only when operating dozens of microservices with a dedicated platform team.
  * **Data & State:** **Amazon S3** (Parquet Data Lake) + **Amazon ElastiCache (Redis)** + **Amazon RDS (PostgreSQL)**.
  * **Secrets & Networking:** Place RDS, ElastiCache, and `ml-engine` in **Private Subnets** inside the **VPC**; expose only the **Application Load Balancer (ALB)** in front of `control-plane`.
  * **Observability:** **Amazon Managed Service for Prometheus (AMP)** + **Amazon Managed Grafana (AMG)** or **CloudWatch Container Insights**.

### 5.2 Google Cloud Platform (GCP) — Simplest Path to Start Fast
* **When to choose:** Lean teams seeking minimal operational overhead (*serverless*) or tight analytics integration.
* **Recommended architecture:**
  * **Containers:** Use **Google Cloud Run** (public `control-plane` with automatic HTTPS; `ml-engine` with internal-only ingress via *Direct VPC Egress*). Cloud Run scales automatically from 1 to N replicas with traffic. For fine-grained node/GPU control later, adopt **GKE (Google Kubernetes Engine)**.
  * **Data & State:** **Google Cloud Storage (GCS)** + **Cloud Memorystore for Redis** + **Cloud SQL (PostgreSQL)**. To run massive analytical SQL queries across the 200M/month history, connect GCS Parquet files directly to **BigQuery**.
  * **Observability:** **Cloud Monitoring** with Prometheus-compatible scraping (*Google Cloud Managed Service for Prometheus*).

### 5.3 Microsoft Azure — Strong Enterprise Integration
* **When to choose:** Organizations with Microsoft/Active Directory (Entra ID) agreements and corporate environments standardized on Azure (`Brazil South`, São Paulo).
* **Recommended architecture:**
  * **Containers:** Use **Azure Container Apps (ACA)** — the simplest option (Kubernetes under the hood without managing nodes), supporting HTTP/KEDA autoscaling and secure internal communication between `control-plane` and `ml-engine`. Use **AKS (Azure Kubernetes Service)** when full cluster control is needed.
  * **Data & State:** **Azure Data Lake Storage Gen2 (ADLS)** + **Azure Cache for Redis** + **Azure Database for PostgreSQL Flexible Server**.
  * **Observability:** **Azure Monitor** + **Azure Managed Grafana** connected to the metrics endpoint.

---

## 6. Cloud Cost Golden Rules (Cloud FinOps)

1. **Single region (`São Paulo / sa-east-1 / southamerica-east1 / brazilsouth`):** keeping `control-plane`, `ml-engine`, and `Redis` in the same availability zone avoids cross-zone data transfer fees and protects the `< 50 ms p99` budget.
2. **Don't spin up Kubernetes unnecessarily on Day 1:** `ECS Fargate` (AWS), `Cloud Run` (GCP), and `Container Apps` (Azure) run the exact same `Dockerfile`s from this repository at a fraction of the operational cost of a Kubernetes cluster (`EKS`/`GKE`/`AKS`).
3. **CPU-only instances for tabular inference:** as proven by the `ONNX Runtime` benchmarks, tabular models (`HistGradientBoosting`) respond in sub-millisecond time on commodity CPUs — do not pay for expensive GPUs for tabular inference.
