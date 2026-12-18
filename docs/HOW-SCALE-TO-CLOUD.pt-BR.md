> **Idioma / Language / 语言:** [English](HOW-SCALE-TO-CLOUD.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](HOW-SCALE-TO-CLOUD.zh-CN.md)

# Como Escalar a POC para a Nuvem (AWS, GCP e Azure)

> Este guia foi escrito para quem não tem experiência prévia com infraestrutura em nuvem. Ele mostra **como transformar o projeto que hoje roda no seu notebook (`Local-First`) em uma plataforma corporativa na nuvem**, explicando **quais serviços usar**, **por quê**, **quando migrar** e **exatamente o que muda no código**.

---

## 1. Visão Geral: Do Seu Notebook para a Nuvem

Na **POC atual (Local-First)**, tudo roda em processos simples na sua máquina para economizar memória (`~5–7 GiB` livres):
* Arquivos **Parquet** no disco (`.data/`) fazem o papel do Data Lake.
* Um array **SoA** na memória RAM do Python (`OnlineFeatureStoreSoA`) guarda as features recentes.
* Arquivos locais e **MLflow** local guardam modelos treinados.
* O **Control Plane (TypeScript)** e o **ML Engine (Python)** rodam como processos locais.

Na **Nuvem (Produção)**, não podemos deixar tudo em um único computador: se a máquina reiniciar, a memória se perde; e se chegarem milhares de requisições por segundo (escala XYZ de 200M/mês), um único servidor não dá conta. Por isso, o blueprint em [docker-compose.yml](../docker-compose.yml) separa cada responsabilidade em um componente especializado:

```mermaid
flowchart TB
    LB["Load Balancer\nAPI Gateway"] --> CP["Control Plane\n(TypeScript)"]
    CP -->|"Inferência\n(< 50 ms p99)"| ML["ML Engine\n(Python + ONNX)"]
    ML <-->|"Features online\n(< 2 ms)"| REDIS["Redis Gerenciado\n(Cache)"]
    CP <-->|"RBAC, FinOps\ne Model Cards"| PG["PostgreSQL\nGerenciado"]
    ML <-->|"Modelos .onnx\ne Métricas"| MLF["MLflow Server\nObject Storage"]
    BATCH["Jobs Batch\n(Treino / Drift)"] -->|"Parquet ZSTD"| LAKE["Data Lake\n(S3 / GCS / ADLS)"]
    CP & ML -->|"Latência e Drift"| OBS["Prometheus\ne Grafana"]
```

---

## 2. Mapa de Serviços: POC Local vs. Docker Compose vs. AWS, GCP e Azure

A tabela abaixo traduz cada peça do [docker-compose.yml](../docker-compose.yml) para os serviços gerenciados oficiais dos três maiores provedores de nuvem:

| Papel na Plataforma | POC Local (Atual) | Docker Compose (Staging) | **AWS** (Amazon) | **GCP** (Google Cloud) | **Azure** (Microsoft) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Data Lake (Bronze / Silver / Gold)** | Pasta `.data/` (`.parquet`) | Volume local / MinIO | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. Online Feature Store (Baixa latência)** | `OnlineFeatureStoreSoA` (RAM) | `redis:7-alpine` | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. Banco Relacional (RBAC, Ledger FinOps, Registry)** | Memória / SQLite local | `postgres:16-alpine` | **Amazon RDS for PostgreSQL** | **Cloud SQL for PostgreSQL** | **Azure Database for PostgreSQL** |
| **4. Containers de Aplicação (`ml-engine` + `control-plane`)** | Processos locais (`uv` + `bun`) | Serviços Docker | **AWS ECS (Fargate)** ou **EKS** | **Google Cloud Run** ou **GKE** | **Azure Container Apps** ou **AKS** |
| **5. Repositório de Imagens Docker** | Build local | Build local | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. Experiment Tracking & Model Registry** | `.data/registry/` + MLflow local | `mlflow` container | **MLflow no ECS + S3 + RDS** (ou SageMaker Registry) | **MLflow no Cloud Run/GKE + GCS** (ou Vertex AI Registry) | **MLflow no Container Apps/AKS** (ou Azure ML Registry) |
| **7. Observabilidade (Latência `p99` & Drift)** | Logs / `bench_engine.py` | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana** (ou CloudWatch) | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **8. Jobs Batch (Geração/Features/Drift)** | CLI `aiplatform-ml` | Cron / Worker | **AWS Batch** ou **ECS Scheduled Tasks** | **Cloud Run Jobs** ou **Cloud Scheduler** | **Azure Container Apps Jobs** |

---

## 3. O que Muda no Código? (Onde Trocar Sem Quebrar a Lógica)

Graças à arquitetura **DOP** (`domain/`, `transformations/`, `effects/`), **você NÃO altera nenhuma regra de negócio, fórmula de feature, kernel Numba de drift ou regra RBAC ao ir para a nuvem**. Você altera apenas a camada de borda (`effects/`):

1. **Armazenamento de Parquet (`services/ml-engine/src/aiplatform_ml/effects/io.py`):**
   * *Hoje:* `scan_parquet(Path(".data/silver/events.parquet"))` lê do SSD local.
   * *Na Nuvem:* passa uma URI de nuvem (`s3://xyz-lake/silver/...`, `gs://xyz-lake/silver/...` ou `abfss://...`). O **Polars** e o **DuckDB** já suportam leitura e escrita direta em S3/GCS/Azure via credenciais de ambiente (IAM Roles), mantendo a compressão `zstd`.
2. **Feature Store Online (`engine/feature_store_soa.py` → adaptador em `effects/`):**
   * *Hoje:* `OnlineFeatureStoreSoA` lê e grava em arrays na própria RAM do worker isolados por `tenant_id`.
   * *Na Nuvem:* com múltiplas réplicas de servidores rodando ao mesmo tempo, a memória precisa ser compartilhada. Criamos um adaptador `RedisFeatureStore` em `effects/` que busca o vetor pré-computado no **Redis** (`ElastiCache` / `Memorystore` / `Azure Cache`) com a mesma assinatura `get_features(entity_id, ts, tenant_id=...)` e o mesmo contrato `FeatureSpec`.
3. **Model Registry & Banco do Control Plane (`services/control-plane/src/effects/`):**
   * *Hoje:* `model_card.json` e `.onnx` ficam em `.data/registry/`, e o orçamento FinOps/contexto ficam em memória.
   * *Na Nuvem:* apontar `MLFLOW_TRACKING_URI` para o servidor **MLflow** conectado ao **PostgreSQL** gerenciado + bucket (S3/GCS/Blob), e persistir contexto de sessão + saldo FinOps no **Redis** / **PostgreSQL**.
4. **Variáveis de Ambiente e Segredos:**
   * Nunca colocar senhas no código. Usar **AWS Secrets Manager**, **GCP Secret Manager** ou **Azure Key Vault** injetados como variáveis de ambiente (`POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `AGENT_AUTH_TOKENS_JSON`, `ML_WORKER_URL`).

---

## 4. Passo a Passo Genérico (Do Zero ao Deploy em Qualquer Nuvem)

Antes de escolher AWS, GCP ou Azure, o fluxo de preparação é o mesmo:

1. **Testar o pacote completo localmente via Docker Compose (opcional em máquina com >= 16 GiB livres ou em VM de Staging):**
   ```bash
   cd cases/aiplatform
   docker compose up --build
   ```
2. **Subir os 3 recursos gerenciados básicos (Stateful):**
   * Crie o **Bucket de Objetos** (para `.parquet` e `.onnx`).
   * Crie o **PostgreSQL** gerenciado (dentro de rede privada/VPC).
   * Crie o **Redis** gerenciado (na mesma região/zona dos containers para manter latência `< 2 ms`).
3. **Publicar as duas imagens Docker (`services/ml-engine/Dockerfile` e `services/control-plane/Dockerfile`):**
   * Faça login no Registry de imagens da nuvem (`ECR` / `Artifact Registry` / `ACR`), faça `docker build` e `docker push`.
4. **Subir os containers Serverless ou Kubernetes:**
   * Suba o `ml-engine` (porta `8000`) **privado** (acessível apenas dentro da rede interna para o `control-plane`).
   * Suba o `control-plane` (porta `3000`) atrás de um **Load Balancer HTTPS**, apontando `ML_WORKER_URL=http://ml-engine:8000`.
5. **Configurar Autoscaling e Alertas:**
   * Regra de escala automática (CPU > 60% ou latência `p99 > 35 ms`).
   * Alerta no **Grafana/Monitoramento** quando `p99 >= 50 ms` ou `PSI >= 0.25`.

---

## 5. Guias Específicos por Provedor (Quando Usar Cada Opção)

### 5.1 Amazon Web Services (AWS) — Padrão Corporativo Mais Comum no Brasil
* **Quando escolher:** Empresas que já operam na AWS (região `sa-east-1`, São Paulo) e precisam de alta maturidade de rede/compliance bancário.
* **Arquitetura recomendada:**
  * **Containers:** Comece com **AWS ECS Fargate** (você não precisa gerenciar servidores Linux nem cluster Kubernetes; basta informar CPU/RAM e a imagem do **Amazon ECR**). Migre para **Amazon EKS** (Kubernetes) apenas quando tiver dezenas de microsserviços e time dedicado de plataforma.
  * **Dados & Estado:** **Amazon S3** (Data Lake Parquet) + **Amazon ElastiCache (Redis)** + **Amazon RDS (PostgreSQL)**.
  * **Segredos & Rede:** Coloque RDS, ElastiCache e o serviço `ml-engine` em **Subnets Privadas** dentro da **VPC**; exponha apenas o **Application Load Balancer (ALB)** na frente do `control-plane`.
  * **Observabilidade:** **Amazon Managed Service for Prometheus (AMP)** + **Amazon Managed Grafana (AMG)** ou **CloudWatch Container Insights**.

### 5.2 Google Cloud Platform (GCP) — Mais Simples para Começar Rápido
* **Quando escolher:** Times enxutos que querem o menor esforço operacional possível (*serverless*) ou forte integração analítica.
* **Arquitetura recomendada:**
  * **Containers:** Use **Google Cloud Run** (`control-plane` público com HTTPS automático; `ml-engine` com acesso interno via *Direct VPC Egress*). O Cloud Run escala automaticamente de 1 a N réplicas conforme o tráfego. Para controle fino de nós/GPU no futuro, use **GKE (Google Kubernetes Engine)**.
  * **Dados & Estado:** **Google Cloud Storage (GCS)** + **Cloud Memorystore for Redis** + **Cloud SQL (PostgreSQL)**. Se quiser consultas SQL analíticas gigantes sobre o histórico de 200M/mês, conecte os arquivos Parquet do GCS diretamente ao **BigQuery**.
  * **Observabilidade:** **Cloud Monitoring** com scraping compatível com Prometheus (*Google Cloud Managed Service for Prometheus*).

### 5.3 Microsoft Azure — Forte Integração Enterprise / Corporativa
* **Quando escolher:** Empresas com contratos Microsoft/Active Directory (Entra ID) e ambiente corporativo já padronizado em Azure (`Brazil South`, São Paulo).
* **Arquitetura recomendada:**
  * **Containers:** Use **Azure Container Apps (ACA)** — é a opção mais simples (baseada em Kubernetes por baixo dos panos, mas sem você precisar gerenciar nós), suportando escalonamento automático HTTP/KEDA e comunicação interna segura entre `control-plane` e `ml-engine`. Use **AKS (Azure Kubernetes Service)** quando precisar de controle total de cluster.
  * **Dados & Estado:** **Azure Data Lake Storage Gen2 (ADLS)** + **Azure Cache for Redis** + **Azure Database for PostgreSQL Flexible Server**.
  * **Observabilidade:** **Azure Monitor** + **Azure Managed Grafana** conectados ao endpoint de métricas.

---

## 6. Regra de Ouro de Custos (FinOps na Nuvem)

1. **Região única (`São Paulo / sa-east-1 / southamerica-east1 / brazilsouth`):** manter `control-plane`, `ml-engine` e `Redis` na mesma zona de disponibilidade evita cobrança de tráfego entre zonas e protege o orçamento de `< 50 ms p99`.
2. **Não ligue Kubernetes à toa no dia 1:** `ECS Fargate` (AWS), `Cloud Run` (GCP) e `Container Apps` (Azure) executam exatamente os mesmos `Dockerfile`s deste repositório com fração do custo operacional de um cluster Kubernetes (`EKS`/`GKE`/`AKS`).
3. **Instâncias sem GPU para inferência tabular:** como provado nos benchmarks de `ONNX Runtime`, modelos tabulares (`HistGradientBoosting`) respondem em sub-milissegundo em CPU comum — não pague por GPUs caras para inferência tabular.
