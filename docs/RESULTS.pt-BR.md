> **Idioma / Language / 语言:** [English](RESULTS.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](RESULTS.zh-CN.md)

# Resultados, Significado e Guia de Replicação — `aiplatform`

> Este documento detalha **todos os números observados** nos testes e benchmarks da POC Local-First, incluindo a **simulação para a volumetria real da população XYZ (200 milhões de transações/mês)** descrita em [BRAINSTORMING.md](../.docs/BRAINSTORMING.md), explica **o que cada métrica significa na prática**, **como a medição foi feita** e **os comandos exatos para replicar tudo do zero**.

---

## 1. Ambiente de Execução (Hardware de Referência)

Conforme documentado em [MACHINE.md](../.docs/MACHINE.md):
* **Processador:** Intel Core i5-1235U (12 threads lógicas; cache L2 `6.5 MiB`, L3 `12 MiB`) — sem GPU dedicada.
* **Memória RAM:** `15 GiB` físicos (`~5–7 GiB` disponíveis em uso típico).
* **Runtimes:** Python `3.10.12` (`uv`) · Bun `1.4.5` / Node `v22.23.2`.

---

## 2. Benchmarks de Performance, Memória & Escala da População (`tests/bench_engine.py`)

### 2.1 Resultados Observados (POC Local + Simulação População 200M/mês)

Os valores abaixo foram medidos diretamente na execução de `tests/bench_engine.py` sobre lotes explícitos de **5.000 transações síncronas** (`OnlineFeatureStoreSoA + OnnxWorker`) e **1.000.000 de transações** para o monitor de *drift* regional (`12` zonas da Grande São Paulo), além do cálculo frente à volumetria de **200.000.000 transações/mês** da empresa XYZ:

| Benchmark | Transações Testadas | Métrica | Valor Observado | Meta / Referência | Status |
| :--- | ---: | :--- | ---: | ---: | :---: |
| **Feature Lookup SoA + ONNX (CPU)** | `5.000` | Latência `p50` (mediana) | **`0.060 ms`** | — | — |
| **Feature Lookup SoA + ONNX (CPU)** | `5.000` | Latência `p95` | **`0.115 ms`** | — | — |
| **Feature Lookup SoA + ONNX (CPU)** | `5.000` | Latência `p99` (cauda) | **`0.160 ms`** | `<= 10.0 ms` (worker) / `< 50.0 ms` (total) | Passou |
| **Feature Lookup SoA + ONNX (CPU)** | `5.000` | Vazão (*throughput*) de 1 worker | **`13.895 req/s`** | `385,8 req/s` (pico 5× de 200M/mês) | Passou (`36,0×` folga) |
| **Monitor de Drift Numba (12 threads)** | `1.000.000` | Tempo total (`12` zonas RMSP) | **`28.297 ms`** | — | — |
| **Monitor de Drift Numba (12 threads)** | `1.000.000` | Vazão (*throughput*) agregada | **`35.338.922 ev/s`** | **`5,66 s`** para processar 200M eventos | Passou |
| **Consumo de Memória do Processo** | Processo completo | Pico de RAM (`Peak RSS`) | **`335.3 MiB`** | `<= 5.5 GiB` (teto local) | Passou |

### 2.2 Simulação para a Volumetria Real da População XYZ (`200M transações/mês`)
De acordo com [BRAINSTORMING.md](../.docs/BRAINSTORMING.md), a operação nacional da XYZ processa **200.000.000 transações/mês**. Antes de detalhar as contas, veja o significado e a origem de cada valor utilizado na simulação:

* **`200.000.000` transações/mês:** volume mensal total da XYZ somando autorizações de cartão, Pix, boletos, concessão de crédito e liquidações.
* **`2.592.000 s` (segundos em 1 mês de 30 dias):** obtido por `30 dias × 24 horas/dia × 60 minutos/hora × 60 segundos/minuto = 30 × 86.400 s = 2.592.000 s`.
* **`5×` (multiplicador de pico):** fator de dimensionamento que representa janelas de alta concorrência (horário de almoço, pagamento de salários, Black Friday) sobre a média uniforme 24/7.
* **`13.895 req/s` (vazão medida do worker):** capacidade de inferência em 1 worker CPU medida diretamente no `bench_engine.py` ao longo de `5.000` chamadas sequenciais (`OnlineFeatureStoreSoA + OnnxWorker`).
* **`35.338.922 eventos/s` (vazão medida do monitor de drift):** taxa paralela em 12 threads via Numba (`compute_zone_psi_numba`) observada no `bench_engine.py` ao varrer `1.000.000` de eventos em `28.297 ms` nas `12` zonas da RMSP.

Cálculos passo a passo a partir desses valores:
* **Taxa média contínua (30 dias):** `200.000.000 / 2.592.000 s = 77,1605 ≈ 77,2 transações/segundo`.
* **Taxa de pico estimado (5× a média sem arredondamento):** `77,1605 × 5 = 385,802 ≈ 385,8 transações/segundo`.
* **Capacidade medida do motor Python (`13.895 req/s` em 1 worker local):** `13.895 / 385,802 = 36,02 ≈ 36,0×` o pico de 5× da população inteira em termos de CPU pura do modelo (em produção na nuvem, múltiplas réplicas são usadas por **redundância, rede e isolamento multi-zona**, não por limitação do motor SoA/ONNX).
* **Capacidade do monitor de *drift* (`35.338.922 eventos/s`):** `200.000.000 / 35.338.922 = 5,659 ≈ 5,66 segundos` de processamento numérico em CPU de 12 threads para calcular o PSI das **200 milhões de transações mensais inteiras**.

#### Isso é Viável em um Cenário Real de Produção?
**Resposta curta: Sim para a arquitetura de computação CPU-only; Não se rodar como um único processo Python em memória.** Eis o porquê:

* **O que É viável em produção real (Computação & Custo):**
  * `0.160 ms p99` (`13.895 req/s`) e `5,66 s` de matemática de *drift* para `200M` de eventos provam que **a inferência do modelo e os kernels estatísticos não são o gargalo** frente ao pico de `385,8 req/s`. Uma fintech real na escala da XYZ consegue servir modelos tabulares de fraude/crédito em **instâncias CPU-only na nuvem**, sem gastar com GPUs ociosas.
* **O que NÃO é viável como está (e por que 1 worker não sustenta o Brasil sozinho):**
  1. **Fila de concorrência HTTP (`0.160 ms` vs. `147.10 ms`):** `13.895 req/s` mede chamadas sequenciais dentro do processo Python. Sob HTTP real (`load_http_bench.ts`, `c=20` contra 1 worker `uvicorn`), o `p99` subiu para **`147.10 ms`** (estourando o SLA de `50 ms`) pelo enfileiramento de conexões em um único processo.
  2. **Estado de features não compartilhado e volátil:** o `OnlineFeatureStoreSoA` atende `50.000` entidades simuladas na RAM de 1 processo, **não** `65M` de clientes entre múltiplas réplicas ou reinícios. Produção exige **Redis gerenciado** (`+1–2 ms` de RTT) para que réplicas *stateless* leiam estado consistente.
  3. **Latência de rede real & Alta Disponibilidade Multi-AZ:** chamadas reais de maquininhas/checkout somam Load Balancer, TLS e rede VPC (`5–15 ms`), além do Control Plane (`2–5 ms`), e tolerância a falhas de host/zona exige **no mínimo 2–3+ réplicas em Zonas de Disponibilidade distintas**.
  4. **I/O em Object Storage para 200M linhas:** os `5,66 s` medem **apenas cálculo em memória**; ler `200M` linhas Parquet do S3/GCS/ADLS consome minutos de I/O, exigindo execução incremental em micro-lotes horários/diários.
* **Veredito:** a arquitetura é **totalmente viável e econômica em produção** quando implantada como **réplicas horizontais *stateless* CPU-only + Redis compartilhado + jobs incrementais em Object Storage** (detalhado em [HOW-SCALE-TO-CLOUD.pt-BR.md](./HOW-SCALE-TO-CLOUD.pt-BR.md)).

### 2.3 O que Esses Números Significam na Prática?
* **O que é `p50`, `p95` e `p99`?**
  * `p50 = 0.060 ms`: metade das `5.000` predições levou no máximo **60 microssegundos**.
  * `p99 = 0.160 ms`: **99% das `5.000` predições** terminaram em **160 microssegundos**.
  * **Por que isso importa:** O orçamento do worker Python é `<= 10 ms` dentro do SLA total de `50 ms`. Sobrar mais de `98%` desse tempo garante margem ampla para rede, serialização HTTP e o Control Plane TypeScript.
* **Por que `Peak RSS = 335.3 MiB` é seguro?**
  * **Zero risco de *swap* ou *OOM Killer* no notebook:** se o processo ultrapassasse os `~5–7 GiB` livres, o Linux começaria a paginar para os `2,0 GiB` de *swap* em disco (destruindo a latência `p99`) ou acionaria o **OOM Killer** para derrubar a aplicação. Ficar em `335.3 MiB` (~6% da RAM livre), mesmo com todo o stack carregado (`Polars`, `NumPy`, `Numba`, `scikit-learn`, `skl2onnx`, `ONNX Runtime`) e `1.000.000` de registros em memória, mantém `> 94%` da RAM intacta e elimina paginação.
  * **Dimensionamento previsível em containers de nuvem:** como os buffers são pré-alocados (`_in_buf`, `_out_buf`) e não crescem a cada requisição, o consumo não sofre picos inesperados sob carga — evitando reinícios por **`OOMKilled` (`exit 137`)** em containers enxutos de `512 MiB – 1 GiB`.

#### Os Números de Latência e Memória da Seção 2.3 São Viáveis em Produção Real?
**Resposta curta: Sim como meta de computação e footprint por réplica; Não se você esperar que 1 processo guarde 65M de clientes em RAM ou entregue `0.160 ms` pela internet.**

* **O que É viável em produção real:**
  * **Sobrar mais de `98%` do orçamento de `10 ms` do worker (`0.160 ms p99`)** abre folga real para rede VPC, checagens do Control Plane e leitura no Redis dentro do SLA total `< 50 ms`.
  * **`~335 MiB RSS` por worker** comprova que uma réplica Python *stateless* cabe com folga em **containers CPU-only enxutos de `512 MiB – 1 GiB`** (ECS Fargate / Cloud Run / Azure Container Apps), barateando o *autoscaling* horizontal.
* **O que NÃO é viável como está (e por quê):**
  1. **`0.160 ms p99` em memória não é o `p99` ponta a ponta real:** chamadas reais somam Load Balancer/TLS (`5–15 ms`), Control Plane (`2–8 ms`), RTT do Redis (`1–2 ms`), serialização HTTP e fila de concorrência (`8.55 ms` em 1 chamada HTTP local no `bun run demo`; `147.10 ms` sob `c=20` em 1 worker).
  2. **`335.3 MiB RSS` cobre `50.000` entidades simuladas, não `65M` de clientes:** manter janelas móveis de `65M` de clientes na RAM do Python não cabe em um container de `512 MiB` nem sincroniza entre réplicas. Em produção, **o estado online sai para o Redis compartilhado**, e **varreduras de drift em 1M+ linhas rodam em jobs batch separados** — mantendo as réplicas de serving leves e *stateless*.
  3. **Necessidade de *warmup* no autoscaling:** o `bench_engine.py` aquece caches com `100` chamadas antes de cronometrar; réplicas novas na nuvem precisam passar por *readiness probe* com aquecimento antes de receber tráfego de checkout para evitar picos de *cold start* no `p99`.

### 2.4 Como Foi Medido (`bench_engine.py`)
1. Treina um `HistGradientBoostingClassifier` em `3.000` amostras sintéticas e exporta para `model.onnx` via `skl2onnx` (`zipmap=False`, `ir_version=10`).
2. Popula `OnlineFeatureStoreSoA` com `1.000` entidades e executa `100` requisições de aquecimento (*warmup*) para estabilizar cache e JIT.
3. Cronometra **`5.000` execuções sequenciais** de `store.get_features(...)` + `worker.predict_one(...)` com `time.perf_counter()`, calculando `p50`, `p95`, `p99` e vazão (`req/s`).
4. Aquece o JIT do Numba e mede `compute_zone_psi_numba` sobre **`1.000.000` de registros** distribuídos em `12` zonas, calculando `eventos/s` e a projeção para `200.000.000`.
5. Lê o pico de memória residente do processo via `resource.getrusage(resource.RUSAGE_SELF).ru_maxrss`.

> *Nota de transparência:* Esse benchmark mede o núcleo Python em memória (`SoA + ONNX Runtime`). Na chamada ponta a ponta real via HTTP (`Control Plane TS → FastAPI Python`), observamos na execução do `bun run demo` latência de **`8.55 ms`** para uma transação unitária em cold/local HTTP — ainda bem abaixo dos `50 ms p99`.

---

## 3. Dataset Sintético Anualizado (`.data/silver/events.parquet`)

Foram gerados **600.000 eventos** diluídos ao longo de **365 dias** na **Grande São Paulo (12 zonas)** com compressão Parquet `zstd`, validados via **DuckDB** (`cli.py generate`):

| Tenant | Eventos Gerados | Ticket Médio (`amount_brl`) | Taxa Positiva (`label == 1`) | Regra de Rótulo Tardio (*Delayed Ground Truth*) |
| :--- | ---: | ---: | ---: | :--- |
| **`payments_fraud`** | `390.594` | `R$ 105,00` | `2,83%` | *Chargeback* / MED confirmado em `7–14` dias |
| **`credit_risk`** | `149.391` | `R$ 105,30` | `4,68%` | Inadimplência (*default*) maturada em `30–90` dias |
| **`internal_ops_agent`** | `60.015` | `R$ 105,12` | `0,98%` | Eventos de conciliação interna (`0` dias) |

---

## 4. Verificações Estáticas, Cobertura, Segurança (SAST), Mutação & Carga HTTP

| Camada | Ferramenta / Suíte | Escopo Verificado | Resultado Observado |
| :--- | :--- | :--- | :--- |
| **Python Qualidade & CC** | `ruff check src tests` | PEP8, imports e **Complexidade Ciclomática (`C901 <= 10`)** | **All checks passed** |
| **Python Tipagem** | `mypy src tests` (`--strict`) | Contratos estritos em 29 arquivos Python | **Success: no issues found in 29 source files** |
| **Python Arquitetura DOP** | `lint-imports` | Prova que `domain/` e `transformations/` não importam `effects/` nem `pandas` (`48` arquivos, `100` dependências) | **Contracts: 2 kept, 0 broken** |
| **Python SAST & Dead Code** | `bandit -r src/` · `vulture src/` | Vulnerabilidades OWASP/SQLi e código órfão | **0 issues Bandit · 0 dead code** |
| **Python Cobertura & Testes** | `pytest --cov=src --cov-branch` | 11 testes (Silver, Paridade Multi-Tenant, Skew, ONNX, Drift, Regressão `prediction.schema.json`, CLI/SoA, Remediações de Segurança) | **11 passed · 84.43% branch coverage** (`100%` em `domain/*`, `inference_ort.py` >=80%) |
| **Python Mutação** | `mutmut` | Mutantes injetados em `transformations/validation.py` | **8/9 mutantes mortos (88.9%)** |
| **TypeScript Tipagem** | `tsc --noEmit` (`strict: true`) | *Branded Types* FSM, `AuthorizedToolCall` RBAC, `resolveJsonModule` | **0 erros** |
| **TypeScript Cobertura & TOP** | `vitest run --coverage` (`v8`) | 13 testes em 4 arquivos (`fast-check`, `@ts-model-checker/core` BFS RBAC, E2E routing, anti-ReDoS/NFKC) | **4 arquivos, 13 tests passed · 92.52% stmts / 82.85% branch** (`100%` em `src/domain/lifecycle.ts` e `src/orchestration/`) |
| **Auditoria Full Audit** | `/security-audit` (`run-3` → `run-4`) | Auditoria adversarial em 6 fases + re-auditoria pós-PR #5 | **0 vulnerabilidades confirmadas restantes** |
| **Carga HTTP Concorrente** | `bun run load` (`load_http_bench.ts`) | `400` requisições com concorrência `20` ponta a ponta (`Control Plane TS → 1 worker FastAPI`) | **`438.7 req/s`** (`> 385,8 req/s` pico 5×), `p50=33.42ms`, `p99=147.10ms` (em 1 único processo Python — justifica múltiplas réplicas em produção) |

---

## 5. Como Replicar Tudo Passo a Passo

Para o guia completo passo a passo (incluindo Swagger UI, `curl` e demo ponta a ponta), consulte [HOW-TO-TEST.pt-BR.md](./HOW-TO-TEST.pt-BR.md). Resumo dos comandos:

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
