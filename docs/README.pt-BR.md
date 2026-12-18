> **Idioma / Language / 语言:** [English](README.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](README.zh-CN.md)

# Plataforma Corporativa de IA/ML, MLOps & Produtização Multi-Tenant (`aiplatform`)

Plataforma multi-tenant de **IA/ML, MLOps e Control Plane Agêntico** construída em arquitetura híbrida **TypeScript (Theorem-Oriented Programming)** + **Python (Data-Oriented Programming & Data-Oriented Design)**, executável em modo **Local-First** na POC e pronta para escalar para **AWS, GCP e Azure**.

---

## 1. Contexto da Empresa e Escala Real

Para preservar a identidade real de mercado mantendo restrições realistas de engenharia, a organização foi anonimizada como **XYZ** — uma **Fintech brasileira de Pagamentos, Crédito e Conta Digital** estruturada a partir de análise empírica da demanda da vertical financeira:

* **200 milhões de transações financeiras / mês** (autorizações de cartão, Pix, boletos, pedidos de crédito e liquidações — média de `77,2 req/s` e **`385,8 req/s`** no pico estimado de 5×).
* **65 milhões de clientes PF** conectados à conta digital e meios de pagamento.
* **600 mil lojistas / clientes PJ** operando maquininhas POS, checkout online e antecipação de recebíveis.
* **1,8 milhão de terminais POS e dispositivos ativos** distribuídos em campo.
* **2.000 cidades brasileiras atendidas**, com forte heterogeneidade de renda, fraude e inadimplência regional.

---

## 2. O Problema de Negócio

Sem uma plataforma central de ML e Agentes, dezenas de *squads* (**Fraude em Pagamentos**, **Risco de Crédito**, **Operações Internas e Compliance**) duplicavam pipelines, servidores HTTP e integrações com LLMs, gerando **cinco dores críticas**:

1. **Training/Serving Skew:** Extrações SQL *ad-hoc* offline divergiam das janelas móveis e do tratamento de nulos no cache online (`0.0` vs. `-1.0` vs. `NaN`), causando queda silenciosa de acurácia em produção.
2. **Longo Time-to-Production e Falta de Governança:** Modelos levavam semanas ou meses para sair do notebook sem *Model Cards* auditáveis, contratos de schema, *Shadow run*, *Canary* ou *rollback* automático.
3. **Drift Regional e Rótulos Tardios:** Contestações de Pix (MED)/*chargeback* levam **7–14+ dias** e *defaults* de crédito levam **30–90 dias** para maturar, mascarando degradações localizadas.
4. **Fragmentação de Agentes Internos Multi-Tenant:** Assistentes internos de funcionários usavam chaves diretas de LLM sem **RBAC Default-Deny**, controle de custos (**FinOps**) ou mascaramento **LGPD**.
5. **Ineficiência Computacional vs. SLA `< 50 ms p99`:** Containers pesados com `pandas` elevavam RAM e latência, ameaçando o orçamento estrito de **`p99 < 50 ms`** ponta a ponta.

---

## 3. Visão Geral da Solução

A plataforma isola três tenants internos — **`payments_fraud`**, **`credit_risk`** e **`internal_ops_agent`** — em dois serviços acoplados por contrato explícito (`contracts/prediction.schema.json`):

* **Control Plane (`services/control-plane` — TypeScript + Bun + Zod):**
  * Máquina de estados tipada (**FSM**) do ciclo de vida (`Draft → Validated → Shadow → Canary → Production → RolledBack`).
  * **RBAC Default-Deny** (`AuthorizedToolCall` com `Symbol` privado), **verificação formal exaustiva em grafo de estados + transpilação TLA+** via `@ts-model-checker/core` (provando o RBAC sem criar usuários fictícios manualmente), *budgets* FinOps por tenant, *guardrails* NFKC contra *prompt injection* e **redação LGPD** (CPF, CNPJ, PAN, Pix e-mail).
  * Orquestração de roteamento Shadow/Canary e gatilhos automáticos de rollback por SLA/drift.
* **ML Engine (`services/ml-engine` — Python 3.10 + Polars + DuckDB + ONNX Runtime + Numba):**
  * **Feature Store Unificada (Teorema 2):** Catálogo declarativo (`feature_catalog.py`) compartilhado entre `.rolling().over()` exato no Polars offline e buffers contíguos em memória **SoA** (`OnlineFeatureStoreSoA`).
  * **Serving Zero-Pandas:** Treino `HistGradientBoostingClassifier`, exportação **ONNX** verificada por `SHA-256` e carregamento direto em memória via bytes verificados no `OnnxWorker`.
  * **Monitor de Drift Regional:** Kernels Numba `@njit(parallel=True)` (**PSI**) + SciPy (**KS**) nas **12 zonas da Grande São Paulo (RMSP)** sobre **600.000 eventos anualizados** em Parquet `zstd`.

### Mapa da Documentação Auxiliar

| Documento | Finalidade |
| :--- | :--- |
| **[Arquitetura da Plataforma](ARCHITECTURE.pt-BR.md)** | Explicação em múltiplos níveis, do negócio ao layout SoA em cache L3, diagramas Mermaid e FSM. |
| **[Resumo da Solução](SOLUTION.pt-BR.md)** | Mapeamento direto de como cada decisão técnica resolve os 5 subproblemas da XYZ. |
| **[Resultados e Replicação](RESULTS.pt-BR.md)** | Métricas de latência, vazão, RAM, simulação para a população (`200M/mês`) e comandos de réplica. |
| **[Como Testar](HOW-TO-TEST.pt-BR.md)** | Passo a passo didático para testar tudo (unitários, Swagger UI e demo do Control Plane). |
| **[Catálogo de Qualidade e Testes](QUALITY-TESTS.pt-BR.md)** | Todos os testes (propriedades `Hypothesis`/`fast-check`, TLA+, mutação, SAST e carga) e interpretação. |
| **[Como Escalar para a Nuvem](HOW-SCALE-TO-CLOUD.pt-BR.md)** | Guia prático do POC Local-First para **AWS**, **GCP** e **Azure**. |

---

## 4. Resumo de Resultados e Métricas

Medições observadas no hardware de referência (`Intel Core i5-1235U`, `12` threads, sem GPU) e projeção sobre **200 milhões de transações/mês** (veja todos os detalhes e como replicar em **[RESULTS.pt-BR.md](RESULTS.pt-BR.md)**):

| Métrica | Valor Observado | Referência / Meta Populacional |
| :--- | ---: | :--- |
| **Latência Worker SoA + ONNX (`p50` / `p99`)** | **`0.060 ms` / `0.160 ms`** | Orçamento worker `<= 10.0 ms` (SLA ponta a ponta `< 50.0 ms`) |
| **Vazão de 1 Worker CPU** | **`13.895 req/s`** | **Folga de `36,0×`** frente ao pico 5× de `385,8 req/s` (`200M/mês`) |
| **Monitor de Drift Numba (`1M` eventos, `12` zonas)** | **`28.297 ms` (`35,34M ev/s`)** | População inteira de **`200M/mês`** processada em **`~5,66 s`** |
| **Carga HTTP Ponta a Ponta (`Control Plane → FastAPI`)** | **`438.7 req/s`** (`400` reqs, `c=20`) | Supera o pico nacional 5× (`385,8 req/s`) em apenas 1 processo Python |
| **Consumo de Memória (`Peak RSS`)** | **`335.3 MiB`** | Margem ampla frente ao teto local (`~5–7 GiB`) |
| **Qualidade, Cobertura & Segurança (TypeScript)** | **`13/13` testes · `92.52%` stmts · `0` erros TS** | Verificação formal BFS/TLA+ aprovada; `0` vulnerabilidades pós-auditoria |
| **Qualidade, Cobertura, Mutação & SAST (Python)** | **`11/11` testes · `84.43%` branch · `8/9` mutantes** | `ruff C901<=10`, `mypy --strict`, `lint-imports`, `bandit`, `0` vulnerabilidades |

> **Tabelas completas, simulação populacional e passo a passo de replicação:** consulte **[RESULTS.pt-BR.md](RESULTS.pt-BR.md)**.
