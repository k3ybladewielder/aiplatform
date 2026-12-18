> **语言 / Language / Idioma:** [English](HOW-SCALE-TO-CLOUD.md) | [Português (PT-BR)](HOW-SCALE-TO-CLOUD.pt-BR.md) | **简体中文 (ZH-CN)**

# 如何将 POC 扩展至云端（AWS、GCP 与 Azure）

> 本指南面向没有云基础设施经验的读者编写，说明**如何将目前运行在笔记本电脑上的工程（`Local-First`）演进为云上企业级平台**，详细介绍**该选用哪些云服务**、**原因**、**何时迁移**以及**代码中具体需要改动哪些地方**。

---

## 1. 概览：从笔记本电脑走向云端

在当前的 **Local-First POC** 中，所有组件都以轻量级本地进程运行，以节省内存（约 `~5–7 GiB` 可用空间）：
* 磁盘上的 **Parquet** 文件（`.data/`）充当数据湖（Data Lake）。
* Python RAM 中的 **SoA** 数组（`OnlineFeatureStoreSoA`）保存近期在线特征。
* 本地文件与本地 **MLflow** 保存已训练的模型。
* **Control Plane (TypeScript)** 与 **ML Engine (Python)** 作为本地进程运行。

而在**云端生产环境**中，我们不能把所有组件放在同一台机器上：一旦机器重启，内存数据就会丢失；而且当每秒涌入数千次请求（XYZ 每月 2 亿笔交易的体量）时，单台服务器也无法独自承受。因此，[docker-compose.yml](../docker-compose.yml) 中的蓝图将每项职责拆分到了专门的组件中：

```mermaid
flowchart TB
    LB["负载均衡器\nAPI Gateway"] --> CP["Control Plane\n(TypeScript)"]
    CP -->|"在线推理\n(< 50 ms p99)"| ML["ML Engine\n(Python + ONNX)"]
    ML <-->|"在线特征\n(< 2 ms)"| REDIS["托管 Redis\n(缓存)"]
    CP <-->|"RBAC、FinOps\n与 Model Cards"| PG["托管 PostgreSQL"]
    ML <-->|".onnx 模型\n与指标"| MLF["MLflow Server\n对象存储"]
    BATCH["批处理任务\n(训练 / 漂移检测)"] -->|"Parquet ZSTD"| LAKE["数据湖\n(S3 / GCS / ADLS)"]
    CP & ML -->|"延迟与漂移"| OBS["Prometheus\n与 Grafana"]
```

---

## 2. 服务映射表：本地 POC vs. Docker Compose vs. AWS、GCP 与 Azure

下表将 [docker-compose.yml](../docker-compose.yml) 中的每个组件对应到三大主流云厂商的官方托管服务：

| 平台角色 | 本地 POC（当前） | Docker Compose（预发 Staging） | **AWS** (Amazon) | **GCP** (Google Cloud) | **Azure** (Microsoft) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. 数据湖 (Bronze / Silver / Gold)** | `.data/` 目录（`.parquet`） | 本地卷 / MinIO | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. 在线特征库（低延迟）** | `OnlineFeatureStoreSoA` (RAM) | `redis:7-alpine` | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. 关系型数据库（RBAC、FinOps 账本、Registry）** | 内存 / 本地 SQLite | `postgres:16-alpine` | **Amazon RDS for PostgreSQL** | **Cloud SQL for PostgreSQL** | **Azure Database for PostgreSQL** |
| **4. 应用容器（`ml-engine` + `control-plane`）** | 本地进程（`uv` + `bun`） | Docker 服务 | **AWS ECS (Fargate)** 或 **EKS** | **Google Cloud Run** 或 **GKE** | **Azure Container Apps** 或 **AKS** |
| **5. Docker 镜像仓库** | 本地构建 | 本地构建 | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. 实验追踪与模型注册表** | `.data/registry/` + 本地 MLflow | `mlflow` 容器 | **ECS 上的 MLflow + S3 + RDS**（或 SageMaker Registry） | **Cloud Run/GKE 上的 MLflow + GCS**（或 Vertex AI Registry） | **Container Apps/AKS 上的 MLflow**（或 Azure ML Registry） |
| **7. 可观测性（`p99` 延迟与漂移）** | 日志 / `bench_engine.py` | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana**（或 CloudWatch） | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **8. 批处理作业（数据生成/特征/漂移）** | `aiplatform-ml` CLI | Cron / Worker | **AWS Batch** 或 **ECS Scheduled Tasks** | **Cloud Run Jobs** 或 **Cloud Scheduler** | **Azure Container Apps Jobs** |

---

## 3. 代码需要改动什么？（如何在不破坏核心逻辑的前提下替换）

得益于 **DOP** 架构分层（`domain/`、`transformations/`、`effects/`），**在上云迁移时，你无需修改任何业务规则、特征公式、Numba 漂移内核或 RBAC 规则**，只需调整边缘基础设施层（`effects/`）：

1. **Parquet 存储（`services/ml-engine/src/aiplatform_ml/effects/io.py`）：**
   * *现在：* `scan_parquet(Path(".data/silver/events.parquet"))` 从本地 SSD 读取。
   * *云端：* 改为传入云存储 URI（`s3://xyz-lake/silver/...`、`gs://xyz-lake/silver/...` 或 `abfss://...`）。**Polars** 与 **DuckDB** 原生支持通过环境凭据（IAM Roles）直接读写 S3/GCS/Azure，同时保留 `zstd` 压缩。
2. **在线特征库（`engine/feature_store_soa.py` → `effects/` 中的适配器）：**
   * *现在：* `OnlineFeatureStoreSoA` 直接读写单个 worker 进程 RAM 中按 `tenant_id` 隔离的数组。
   * *云端：* 当多个服务副本同时运行时，特征状态必须共享。我们在 `effects/` 中新增一个 `RedisFeatureStore` 适配器，从 **Redis**（`ElastiCache` / `Memorystore` / `Azure Cache`）读取预计算的特征向量，并保持完全相同的 `get_features(entity_id, ts, tenant_id=...)` 方法签名与 `FeatureSpec` 契约。
3. **模型注册表与 Control Plane 数据库（`services/control-plane/src/effects/`）：**
   * *现在：* `model_card.json` 和 `.onnx` 存放在 `.data/registry/`，FinOps 预算与会话上下文保存在内存中。
   * *云端：* 将 `MLFLOW_TRACKING_URI` 指向连接着托管 **PostgreSQL** 和对象存储桶（S3/GCS/Blob）的 **MLflow** 服务，并将对话上下文与 FinOps 余额持久化到 **Redis** / **PostgreSQL**。
4. **环境变量与密钥管理：**
   * 切勿将密码硬编码在代码中。应使用 **AWS Secrets Manager**、**GCP Secret Manager** 或 **Azure Key Vault**，以环境变量形式注入容器（`POSTGRES_PASSWORD`、`REDIS_PASSWORD`、`AGENT_AUTH_TOKENS_JSON`、`ML_WORKER_URL`）。

---

## 4. 通用部署步骤（在任意云平台从零到上线）

无论选择 AWS、GCP 还是 Azure，部署准备流程都是一致的：

1. **通过 Docker Compose 在本地验证完整编排（可选，需具备 >= 16 GiB 可用内存的开发机或 Staging 虚拟机）：**
   ```bash
   cd cases/aiplatform
   docker compose up --build
   ```
2. **创建 3 个基础有状态托管资源（Stateful）：**
   * 创建**对象存储桶**（用于存放 `.parquet` 与 `.onnx`）。
   * 创建托管 **PostgreSQL**（部署在私有网络 / VPC 内）。
   * 创建托管 **Redis**（与计算容器位于同一区域/可用区，确保 `< 2 ms` 访问延迟）。
3. **构建并推送两个 Docker 镜像（`services/ml-engine/Dockerfile` 与 `services/control-plane/Dockerfile`）：**
   * 登录云厂商镜像仓库（`ECR` / `Artifact Registry` / `ACR`），执行 `docker build` 与 `docker push`。
4. **部署 Serverless 容器或 Kubernetes 服务：**
   * 将 `ml-engine`（端口 `8000`）部署为**内部私有服务**（仅允许内网中的 `control-plane` 访问）。
   * 将 `control-plane`（端口 `3000`）挂载在 **HTTPS 负载均衡器**之后，并配置 `ML_WORKER_URL=http://ml-engine:8000`。
5. **配置自动扩缩容（Autoscaling）与告警：**
   * 配置自动扩容策略（CPU > 60% 或 `p99` 延迟 > 35 ms）。
   * 在 **Grafana/监控平台**配置告警规则：当 `p99 >= 50 ms` 或 `PSI >= 0.25` 时触发告警。

---

## 5. 各云厂商选型指南（何时选择哪种方案）

### 5.1 Amazon Web Services (AWS) —— 巴西企业界最常见的标准架构
* **何时选择：** 已经运行在 AWS（如圣保罗区域 `sa-east-1`）且对网络隔离与银行级合规有高成熟度要求的企业。
* **推荐架构：**
  * **容器层：** 起步优先使用 **AWS ECS Fargate**（无需管理 Linux 节点或 Kubernetes 集群，只需声明 CPU/内存规格和 **Amazon ECR** 镜像即可）。仅当拥有数十个微服务及专职平台团队时，再迁移至 **Amazon EKS**（Kubernetes）。
  * **数据与状态：** **Amazon S3**（Parquet 数据湖）+ **Amazon ElastiCache (Redis)** + **Amazon RDS (PostgreSQL)**。
  * **密钥与网络：** 将 RDS、ElastiCache 与 `ml-engine` 服务置于 **VPC** 内的**私有子网（Private Subnets）**中；仅对外暴露 `control-plane` 前置的 **Application Load Balancer (ALB)**。
  * **可观测性：** **Amazon Managed Service for Prometheus (AMP)** + **Amazon Managed Grafana (AMG)** 或 **CloudWatch Container Insights**。

### 5.2 Google Cloud Platform (GCP) —— 最适合快速上线与精简运维
* **何时选择：** 希望以最低运维投入实现纯 *serverless* 部署，或需要深度数据分析集成的精干团队。
* **推荐架构：**
  * **容器层：** 使用 **Google Cloud Run**（`control-plane` 对外提供自动 HTTPS 访问；`ml-engine` 通过 *Direct VPC Egress* 提供内网访问）。Cloud Run 可随流量自动在 1 到 N 个副本间弹性伸缩。未来若需对节点或 GPU 进行精细调度，可迁移至 **GKE (Google Kubernetes Engine)**。
  * **数据与状态：** **Google Cloud Storage (GCS)** + **Cloud Memorystore for Redis** + **Cloud SQL (PostgreSQL)**。如需对每月 2 亿笔交易的历史数据运行超大规模 SQL 分析，可直接将 GCS 上的 Parquet 文件挂载至 **BigQuery**。
  * **可观测性：** **Cloud Monitoring** 配合兼容 Prometheus 的指标抓取（*Google Cloud Managed Service for Prometheus*）。

### 5.3 Microsoft Azure —— 强企业级与微软生态集成
* **何时选择：** 已签订微软企业协议 / 使用 Active Directory (Entra ID)，且基础设施已标准化在 Azure（圣保罗区域 `Brazil South`）的企业。
* **推荐架构：**
  * **容器层：** 使用 **Azure Container Apps (ACA)** —— 这是最简洁的方案（底层基于 Kubernetes，但无需人工维护节点），原生支持基于 HTTP/KEDA 的自动扩缩容以及 `control-plane` 与 `ml-engine` 之间的安全内网通信。需要完全集群控制权时再选用 **AKS (Azure Kubernetes Service)**。
  * **数据与状态：** **Azure Data Lake Storage Gen2 (ADLS)** + **Azure Cache for Redis** + **Azure Database for PostgreSQL Flexible Server**。
  * **可观测性：** **Azure Monitor** + **Azure Managed Grafana** 对接服务指标端点。

---

## 6. 云端成本黄金法则（Cloud FinOps）

1. **单区域部署（`圣保罗 / sa-east-1 / southamerica-east1 / brazilsouth`）：** 将 `control-plane`、`ml-engine` 和 `Redis` 部署在同一可用区（AZ），既可避免跨区流量费用，又能守住 `< 50 ms p99` 的延迟预算。
2. **第一天不要盲目上 Kubernetes：** `ECS Fargate` (AWS)、`Cloud Run` (GCP) 和 `Container Apps` (Azure) 可以直接运行本仓库中完全相同的 `Dockerfile`，而运维成本仅为 Kubernetes 集群（`EKS`/`GKE`/`AKS`）的一小部分。
3. **表格型模型推理无需 GPU 实例：** 如 `ONNX Runtime` 基准测试所证实，表格模型（`HistGradientBoosting`）在普通 CPU 上即可实现亚毫秒级响应 —— 切勿为表格类推理购买昂贵的 GPU 实例。
