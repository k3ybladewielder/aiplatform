> **Idioma / Language / 语言:** [English](ARCHITECTURE.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Arquitetura da Plataforma — `aiplatform` (Do Negócio ao Hardware)

> Este documento explica a arquitetura da plataforma de **Inteligência Artificial (IA)** e **Machine Learning Operations (MLOps)** da empresa fictícia **XYZ** (Fintech de Pagamentos, Crédito e Conta Digital), partindo da visão mais simples e abstrata até os detalhes internos de código, memória e processador.

---

## Nível 1 — Visão Executiva: O que é a Plataforma e Quem a Usa?

Imagine uma Fintech com dezenas de times de tecnologia (*squads*). Sem uma plataforma central, cada time constrói do zero seus próprios scripts de dados, servidores de modelos e integrações com modelos de linguagem (**Large Language Models — LLMs**). Isso gera lentidão, erros silenciosos em produção e riscos de segurança.

A plataforma `aiplatform` resolve isso centralizando **três públicos internos (tenants)** em uma infraestrutura compartilhada e isolada:

1. **`payments_fraud` (Fraude em Pagamentos):** decide em **milissegundos**, durante um pagamento com cartão ou Pix, se a transação é legítima ou fraudulenta.
2. **`credit_risk` (Risco de Crédito):** avalia concessão de crédito e limites para clientes Pessoa Física (PF) e Pessoa Jurídica (PJ).
3. **`internal_ops_agent` (Assistente Interno de Operações):** ajuda funcionários de *backoffice* e conciliação a investigar repasses e abrir contestações, com regras rígidas de segurança para ninguém acessar ferramentas ou dados sem permissão.

```mermaid
flowchart LR
    A["Pagamento / Crédito\nAnalista Interno"] --> B["Control Plane\n(TypeScript)"]
    B -->|"ML síncrono\n(Fraude / Crédito)"| C["ML Engine\n(Python + ONNX)"]
    B -->|"Agentes Internos\n(RBAC + Guardrails)"| D["Gateways Seguros\n(MCP + Model)"]
    C --> E["Feature Store\nem Memória (SoA)"]
    C --> F["Monitor de Drift\n(12 Zonas RMSP)"]
```

---

## Nível 2 — Por que Dois Serviços? (`control-plane` em TypeScript + `ml-engine` em Python)

A plataforma é dividida em dois serviços que conversam por contratos explícitos (`contracts/prediction.schema.json`), cada um na linguagem em que entrega o melhor resultado:

| Serviço | Linguagem | Responsabilidade Principal | Por que essa linguagem? |
| :--- | :--- | :--- | :--- |
| **`services/control-plane`** | **TypeScript** (`strict: true`) | Porta de entrada, regras de acesso (**Role-Based Access Control — RBAC**), máquina de estados de deploy (*Shadow/Canary/Rollback*), *guardrails* de **Lei Geral de Proteção de Dados (LGPD)** e gateways de agentes. | Sistema de tipos forte que bloqueia estados inválidos já na compilação e ecossistema nativo para APIs, JSON Schema (`Zod`) e verificação formal (`@ts-model-checker/core`). |
| **`services/ml-engine`** | **Python 3.10** (`uv`) | Geração/processamento de dados em lote, cálculo de variáveis (*features*), treino de modelos (`scikit-learn`), exportação **Open Neural Network Exchange (ONNX)**, inferência rápida e cálculo paralelo de *drift*. | Ecossistema líder em dados e ML (**Polars**, **DuckDB**, **NumPy**, **Numba**, **ONNX Runtime**). |

### Como os Dois Lados Evitam Erros de Comunicação (*Schema Drift*)
Em vez de cada serviço inventar suas próprias regras de entrada, ambos seguem o contrato único [prediction.schema.json](../contracts/prediction.schema.json):
* O **TypeScript** valida a entrada com `Zod`.
* O **Python** valida na borda do `FastAPI` (`effects/api.py`) com `Pydantic`.
* Se um campo obrigatório faltar ou um `tenant_id` não existir, a requisição é barrada antes de tocar o modelo.

---

## Nível 3 — Fluxos Principais da Plataforma (Diagramas de Sequência e Estado)

### 3.1 Fluxo de Predição Síncrona (`< 50 ms p99`) com Orçamento Dividido
Quando ocorre um pagamento ou pedido de crédito, o pedido atravessa o sistema dentro de um orçamento rigoroso de tempo (**Service Level Agreement — SLA** de `p99 < 50 ms`, ou seja, 99% das requisições respondem em menos de 50 milissegundos):

```mermaid
sequenceDiagram
    autonumber
    participant App as "Cliente\n(Checkout/Crédito)"
    participant CP as "Control Plane TS\n(<= 8 ms)"
    participant IPC as "IPC Local\n(<= 3 ms)"
    participant ML as "ML Worker Python\n(<= 10 ms)"
    participant FS as "Feature Store\n(SoA)"
    participant ORT as "ONNX Runtime\n(CPU)"

    App->>CP: POST /predict (tenant, entity, zone)
    CP->>CP: Canary por hash (request_id)
    CP->>IPC: Payload (prediction.schema.json)
    IPC->>ML: FastAPI (PredictionRequest)
    ML->>FS: get_features(entity_id, ts)
    FS-->>ML: Vetor float32 (24h / 7d)
    ML->>ORT: predict_one(buffer float32)
    ORT-->>ML: Score [0.0 .. 1.0]
    ML-->>CP: PredictionResponse
    CP-->>App: Resposta (< 50 ms p99)
```

### 3.2 Ciclo de Vida Governado de Modelos (Prevenindo Deploys Inseguros)
Um modelo nunca vai direto do notebook do cientista de dados para os clientes reais. No módulo [lifecycle.ts](../services/control-plane/src/domain/lifecycle.ts), cada estágio é um tipo diferente em TypeScript — é **impossível compilar código** que pule etapas:

```mermaid
stateDiagram-v2
    [*] --> Draft: Treino concluído
    Draft --> Validated: ModelCard (AUC > 0.5)
    Validated --> Shadow: Espelhamento
    Shadow --> Canary: p99 < 50ms e paridade
    Canary --> Production: Aprovado
    Shadow --> RolledBack: SLA / Drift crítico
    Canary --> RolledBack: SLA / Drift crítico
    Production --> RolledBack: SLA / Drift crítico
```

### 3.3 Fluxo Seguro de Assistentes Internos (`internal_ops_agent`)
Funcionários internos usam assistentes para consultar repasses ou abrir disputas. A segurança funciona no modelo **Default-Deny** (tudo é proibido por padrão, salvo autorização explícita):

```mermaid
flowchart TD
    U["Analista Interno\nenvia prompt"] --> G["Guardrails\n(guardrails.ts)"]
    G -->|"Prompt Injection"| B1["Bloqueio\nimediato"]
    G -->|"Texto limpo"| R["Redação PII LGPD\n(CPF, CNPJ, Pix)"]
    R --> MG["Model Gateway\n(Saldo FinOps >= 0)"]
    MG --> RBAC["RBAC Gate\n(rbac.ts)"]
    RBAC -->|"Sem permissão"| B2["Negado\n(RBAC_DENIED)"]
    RBAC -->|"AuthorizedToolCall"| MCP["MCP Gateway\n(Zod + Executa)"]
```

---

## Nível 4 — Paradigmas de Engenharia Dentro do Código

Para manter o código previsível, fácil de testar e rápido em hardware modesto, usamos três paradigmas complementares:

1. **Data-Oriented Programming (DOP) — No pipeline de dados Python:**
   * **`domain/`**: guarda apenas definições puras (constantes, contratos de schema, `FeatureSpec`, `Result`). **Zero leitura de disco ou rede.**
   * **`transformations/`**: funções puras que recebem dados e devolvem novos dados (`LazyFrame -> LazyFrame`), sem efeitos colaterais (ex.: `bronze_to_silver` em [silver.py](../services/ml-engine/src/aiplatform_ml/transformations/silver.py), `compute_offline_features_exact` em [features.py](../services/ml-engine/src/aiplatform_ml/transformations/features.py)).
   * **`effects/`**: única camada autorizada a ler/gravar arquivos Parquet, consultar DuckDB ou expor APIs HTTP (`io.py`, `simulator_io.py`, `trainer.py`, `api.py`).
   * Essa separação é garantida automaticamente pela ferramenta `import-linter` (se alguém tentar importar `effects` ou `pandas` dentro de `domain/`, o build quebra).

2. **Theorem-Oriented Programming (TOP) — Nos contratos e governança:**
   * Antes de implementar, definimos invariantes (ex.: *saldo FinOps nunca fica negativo*, *analista de operações nunca aprova crédito*, *vetor online = vetor offline dentro de `1e-5`*).
   * No TypeScript, usamos **capability tokens** (`AuthorizedToolCall`) e **model checking formal** via `@ts-model-checker/core` (`verifySpec`), que explora matematicamente todos os estados possíveis do protocolo RBAC sem depender da criação manual de usuários fictícios, além de auditar logs com `validateExecutionTrace()`.

3. **Data-Oriented Design (DOD) — No caminho crítico (`engine/`):**
   * Ao contrário da programação orientada a objetos tradicional (muitos objetos espalhados na memória RAM), o núcleo `engine/` organiza os dados em **Structure of Arrays (SoA)**: vetores contíguos compactos de números (`float32`, `int64`, `uint8`).

---

## Nível 5 — Camada Low-Level: Memória, Cache L3 e Processador

O projeto foi otimizado para rodar localmente no hardware descrito em [MACHINE.md](../.docs/MACHINE.md): **Intel Core i5-1235U** (12 threads, cache L3 de `12 MiB`) e **`~5–7 GiB` de RAM livre**, sem GPU dedicada.

* **Por que proibimos `pandas`:** `pandas` cria objetos Python pesados e cópias implícitas que multiplicam o uso de RAM. Usamos **Polars** (processamento colunar em Rust com execução preguiçosa/*streaming*), **DuckDB** e **Parquet comprimido com `zstd`**.
* **Feature Store Online em SoA (`engine/feature_store_soa.py`):** guarda histórico numérico em matrizes contíguas `float32`/`int64` particionadas por `tenant_id` sob `threading.Lock`, retornando cópias seguras de buffer.
* **Inferência `ONNX Runtime` (`engine/inference_ort.py`):** o modelo `HistGradientBoostingClassifier` é compilado para um grafo `.onnx` leve executado em C++ com buffer de entrada reutilizável (`intra_op_num_threads=2`), carregado diretamente de bytes verificados por `SHA-256`.
* **Monitor de Drift em Paralelo (`engine/drift_kernels.py`):** calcula o **Population Stability Index (PSI)** nas **12 zonas da Grande São Paulo (RMSP)** usando `@njit(parallel=True)` do **Numba** (compilado para código de máquina nativo nas 12 threads). Os histogramas das 12 zonas (`12 × 10 × float32 = 480 bytes`) cabem inteiros dentro do cache L1/L2/L3 do processador, evitando idas lentas à memória RAM principal.
