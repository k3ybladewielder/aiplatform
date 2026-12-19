> **Idioma / Language / 语言:** [English](QUALITY-TESTS.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](QUALITY-TESTS.zh-CN.md)

# Catálogo de Testes, Qualidade & Interpretação de Resultados — `aiplatform`

> **Última rodada verificada:** `2026-12-18T19:50:54-03:00` · **Ambiente:** POC Local-First ([MACHINE.md](../.docs/MACHINE.md)) · **Comandos de execução:** [HOW-TO-TEST.pt-BR.md](./HOW-TO-TEST.pt-BR.md).

Este documento cataloga **todos os testes originais e os novos testes adicionados** (baseados em `quality-testing` e nas auditorias de segurança `run-3` → `run-4`), explica **o que cada métrica mede**, **como interpretar seus valores** e **o significado exato dos resultados observados**.

---

## 1. Visão Geral da Última Rodada (`2026-12-18`)

| Categoria | Serviço | Ferramenta / Arquivo | Resultado Verificado | Meta / Gate |
| :--- | :--- | :--- | :--- | :---: |
| **Lint & Complexidade (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 erros |
| **Tipagem Estrita** | Python | `mypy src tests` (`--strict`) | **0 erros** em `29` arquivos | 0 erros |
| **Pureza Arquitetural (DOP)** | Python | `lint-imports` | **2 contratos mantidos, 0 quebrados** (`48` arquivos, `100` dependências) | 0 violações |
| **SAST (Segurança Estática)** | Python | `bandit -r src/` | **0 vulnerabilidades** | 0 médias/altas |
| **Código Morto (Dead Code)** | Python | `vulture src/ --min-confidence=80` | **0 ocorrências** | 0 |
| **Testes + Branch Coverage** | Python | `pytest --cov=src --cov-branch` | **11 passed · `84.43%` branch coverage** | `>= 80%` |
| **Teste de Mutação** | Python | `mutmut` (`validation.py`) | **8/9 mutantes mortos (`88.9%`)** | `>= 70%` |
| **Tipagem Estrita (TOP)** | TypeScript | `tsc --noEmit` (`strict: true`) | **0 erros** | 0 erros |
| **Testes + Coverage (`v8`)** | TypeScript | `vitest run --coverage` | **4 arquivos, 13 passed · `92.52%` stmts / `82.85%` branch** | `>= 80%` |
| **Verificação Formal (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`** (`RbacDefaultDeny` + `validateExecutionTrace`) | `PASSED` |
| **Auditoria de Segurança (Full Audit)** | Ambos + CI | `/security-audit` (`run-3` → `run-4`) | **0 vulnerabilidades confirmadas restantes** | 0 confirmadas |
| **Carga HTTP Concorrente** | TS → Python | `bun run load` (`load_http_bench.ts`) | **`438.7 req/s`** (`p50=33.42ms`, `p99=147.10ms`) | `>= 385,8 req/s` |
| **Benchmark Núcleo DOD/ONNX** | Python | `tests/bench_engine.py` | **`0.160 ms p99`** (`13.895 req/s`) · Drift `1M`: **`28.3 ms`** | `< 10 ms` worker |

---

## 2. Todos os Testes Implementados (O Que Cada Um Faz)

### 2.1 Testes Originais das Fases 1–5
1. **[test_phase1_silver.py](../services/ml-engine/tests/test_phase1_silver.py) (Propriedades DOP — `Hypothesis`):** Gera dezenas de lotes aleatórios de transações e prova que `bronze_to_silver` sempre respeita `SILVER_EVENTS_SCHEMA`, remove duplicatas por `event_id` e mantém `day_of_year` (`1..365`) e `hour_of_day` (`0..23`) válidos.
2. **[test_phase2_parity.py](../services/ml-engine/tests/test_phase2_parity.py) (Paridade Multi-Tenant Online/Offline + Impacto de *Skew*):** Usa `Hypothesis` (`test_theorem2_online_offline_parity`) sobre múltiplos tenants (`credit_risk`, `payments_fraud`, `tenant_c`) e múltiplas entidades para provar que `OnlineFeatureStoreSoA` e `compute_offline_features_exact` produzem o mesmo vetor dentro de `1e-4` (`float32`), e (`test_skew_impact_experiment`) comprova que injetar *skew* proposital derruba a AUC do `HistGradientBoostingClassifier` em mais de `0.10`.
3. **[test_phase3_onnx.py](../services/ml-engine/tests/test_phase3_onnx.py) (Exportação ONNX + Latência CPU):** Treina o modelo, exporta para `.onnx` via `skl2onnx` + `model_card.json` e mede 100 inferências reais no `OnnxWorker` garantindo `p99 < 10 ms`.
4. **[test_phase4_drift.py](../services/ml-engine/tests/test_phase4_drift.py) (Drift Regional Localizado + Proxies):** Injeta choque apenas na Zona Leste (`zone=1`) e ABC (`zone=6`), provando `PSI > 0.25` e `KS p-value < 0.01` nessas zonas enquanto todas as outras 10 permanecem estáveis (`PSI < 0.10`).
5. **[lifecycle.canary.test.ts](../services/control-plane/tests/lifecycle.canary.test.ts) (FSM & Roteamento Canary):** Valida a promoção `Draft → Validated → Shadow → Canary → Production`, estabilidade do hash em `[0, 99]` (`fast-check`) e *rollback* automático quando `p99 >= 50 ms`.
6. **[gateway.security.test.ts](../services/control-plane/tests/gateway.security.test.ts) (Segurança Agêntica, ReDoS & LGPD):** Valida bloqueio de *prompt injection*, redação de CPF/CNPJ/Pix/PAN (inclusive e-mails Pix com pontuação prefixada), backtracking linear em `PIX_EMAIL_REGEX`, rejeição de estouro pós-NFKC (`> 4096`), isolamento cross-tenant no `IsolatedContextManager`, RBAC *Default-Deny*, curto-circuito FinOps e saldo `>= 0` (`fast-check`).
7. **[contracts.top.test.ts](../services/control-plane/tests/contracts.top.test.ts) (Verificação Formal `@ts-model-checker/core`):** Executa busca exaustiva em grafo de estados (estilo TLA+) sobre o modelo `RbacDefaultDeny`, gera `.tla` e valida logs reais com `validateExecutionTrace()`.

### 2.2 Novos Testes Adicionados via `quality-testing` & Auditoria de Segurança
8. **[test_contract_and_coverage.py](../services/ml-engine/tests/test_contract_and_coverage.py) (Regressão de Contrato + Cobertura de Borda + Segurança):** Verifica que `PredictionRequest` (`Pydantic`) continua 100% sincronizado com [prediction.schema.json](../contracts/prediction.schema.json), exercita caminhos de erro e comprova as remediações de segurança: limites e isolamento por `tenant_id` no `OnlineFeatureStoreSoA` e `compute_offline_features_exact`, imunidade a TOCTOU por symlink no `scan_parquet`, bloqueio de symlinks ancestrais no `generate_bronze_dataset` e rejeição de traversal/symlinks + carregamento via bytes verificados no `ensure_serving_workers`.
9. **[e2e.routing.test.ts](../services/control-plane/tests/e2e.routing.test.ts) (Contrato Cruzado TS + E2E HTTP):** Valida sincronia do [prediction.schema.json](../contracts/prediction.schema.json) com o `Zod` em TypeScript (`400` para `zone_id=99`), exercita todas as rotas HTTP de `handleRequest` (`/health`, `/predict`, `/agent/chat`, `/agent/tool`, `404`) e todos os ramos de rejeição de `lifecycle.ts` e `drift-rollback-policy.ts`.
10. **Análises Estáticas de Qualidade & Segurança:** Complexidade Ciclomática (`ruff C901 <= 10`) garantindo funções curtas e testáveis; SAST (`bandit`) buscando vulnerabilidades em Python (ex.: SQL injection, `eval`, segredos); e Dead Code (`vulture`) identificando funções, variáveis ou imports sem uso.
11. **Teste de Mutação (`mutmut`):** Altera operadores do código (`==` → `!=`, `if A:` → `if not A:`) para medir se os testes realmente detectam defeitos sutis.
12. **Carga HTTP Concorrente ([load_http_bench.ts](../services/control-plane/tests/load_http_bench.ts) & [load_k6.js](../services/control-plane/tests/load_k6.js)):** Dispara lotes simultâneos (`concurrency=20`) através de HTTP real (`Control Plane TS → FastAPI Python`) para medir comportamento sob fila de rede.
13. **Test Impact Analysis — TIA ([run_tia.py](../services/ml-engine/scripts/run_tia.py), [test_tia_runner.py](../services/ml-engine/tests/test_tia_runner.py) & `vitest --changed`):** Constrói um grafo estático de dependências reversas via AST em Python e usa o grafo nativo de diff do Vitest em TypeScript para que PRs e iterações locais executem **apenas os testes impactados pelos arquivos alterados** (voltando para a suíte completa automaticamente se contratos compartilhados ou manifestos mudarem).
14. **CI Quality Gate ([quality-gate.yml](../.github/workflows/quality-gate.yml)):** Automatiza checks estáticos, SAST, dead code, execução seletiva via TIA em `pull_request` e branch coverage `>= 80%` completo em `push` na `main`.

---

## 3. Como Interpretar Cada Métrica e os Resultados Observados

### 3.1 Cobertura de Ramificações (*Branch Coverage*) — `84.43%` (Python) e `82.85%` (TS)
* **Como interpretar:** Diferente da cobertura simples de linhas, *branch coverage* mede se **os dois lados de cada `if`/`else`** (caminho feliz **e** caminho de erro) foram testados. Abaixo de `80%` indica pontos cegos em tratamentos de erro.
* **O que os resultados significam:**
  * Em TypeScript, `src/domain/lifecycle.ts`, `src/domain/result.ts`, `src/gateway/mcp-gateway.ts` e `src/orchestration/` atingiram **100%** — nenhuma regra de negócio ou decisão de rollback ficou sem teste.
  * Em Python, os módulos centrais (`domain/*`, `transformations/drift_prep.py`, `transformations/validation.py`) atingiram **100%** e `feature_store_soa.py` atingiu **`94%`**, mantendo o projeto em **`84.43%`** (acima da meta de `80%`) mesmo após a inclusão das proteções detalhadas de `O_NOFOLLOW`/TOCTOU em `io.py` e `bootstrap.py`.

### 3.2 Complexidade Ciclomática (`C901`) & SAST (`bandit`) — `0` falhas após correções
* **Como interpretar:** Cada `if`/`for`/`and` soma `+1` na complexidade ciclomática (`CC`). Acima de `10`, a função fica difícil de testar por completo. O `bandit` procura padrões perigosos (CWEs).
* **O que os resultados significam:**
  * A regra `C901` revelou na prática que `compute_zone_psi_numba` tinha `CC=12` e `_verify_existing_artifact` tinha `CC=12`; ao extrair `_fill_zone_hist` e `_verify_model_card_digest`, eliminamos duplicação e mantivemos todo o projeto em `CC <= 10`.
  * O `bandit` identificou originalmente `B608` em SQL do DuckDB em `cli.py`; ao substituir por consulta parametrizada (`params=[str(silver_path)]`), eliminamos o risco de SQL injection.

### 3.3 Teste de Mutação (`mutmut`) — `8/9` mortos (`88.9%`)
* **Como interpretar:** Cada alteração artificial de código é um *mutante*. Se os testes falham, o mutante foi **morto** (bom); se passam, ele **sobreviveu** (indica asserção fraca ou mutante equivalente). A meta para lógica crítica é `>= 70%`.
* **O que os resultados significam:** `88.9%` confirma que as asserções de `test_contract_and_coverage.py` realmente validam o comportamento de `validation.py` — não são testes superficiais.

### 3.4 Verificação Formal (`@ts-model-checker/core`) — `PASSED`
* **Como interpretar:** `PASSED` significa que a busca em largura (BFS) visitou **todos os estados alcançáveis** da especificação sem encontrar nenhuma violação das invariantes (`no_privilege_escalation`, `finops_non_negative`), e `validateExecutionTrace()` confirmou que a sequência de logs simulada respeita a máquina de estados formal.

### 3.5 Núcleo em Memória (`0.160 ms p99`) vs. Carga HTTP Concorrente (`147.10 ms p99` em `438.7 req/s`)
* **Como interpretar:**
  * `bench_engine.py` mede apenas o cálculo numérico em memória (`13.895 req/s`, `p99 = 0.160 ms`).
  * `load_http_bench.ts` joga `20` requisições HTTP simultâneas em cima de **1 único processo Python `uvicorn`**.
* **O que os resultados significam:**
  * A vazão observada (`438.7 req/s`) já supera o pico de 5× da população XYZ (`385,8 req/s`), **porém** a latência de cauda sobe de `0.160 ms` para `147.10 ms` quando `20` chamadas concorrentes enfileiram em um único worker síncrono.
  * **Conclusão de engenharia:** o resultado comprova na prática por que, ao subir para nuvem ([HOW-SCALE-TO-CLOUD.pt-BR.md](./HOW-SCALE-TO-CLOUD.pt-BR.md)), rodamos **múltiplas réplicas do `ml-engine`** atrás do Load Balancer: o gargalo não é o modelo ONNX, e sim a fila de conexões em um processo único local.

### 3.6 Test Impact Analysis (TIA) — Execução Seletiva e Benefícios
* **Como funciona:**
  * **Python (`services/ml-engine/scripts/run_tia.py`):** analisa `src/` e `tests/` com o módulo `ast` do Python para montar um grafo transitivo de dependências reversas sobre o `git diff`. Alterar `engine/drift_kernels.py` roda apenas `test_phase4_drift.py`; alterar `docs/` pula o `pytest`; alterar manifestos ou contratos compartilhados (`pyproject.toml`, `uv.lock`, `contracts/prediction.schema.json`) aciona automaticamente toda a suíte com cobertura.
  * **TypeScript (`services/control-plane`):** executa `vitest run --changed <baseRef> --passWithNoTests`, usando o grafo de módulos do Vitest para ignorar testes não afetados.
* **Principais benefícios de engenharia:**
  * **Feedback muito mais rápido em PRs e no dia a dia:** mudanças localizadas rodam em fração do tempo, sem reexecutar treinos ONNX ou geração aleatória do `Hypothesis` em módulos intactos.
  * **Economia de computação no CI:** PRs exclusivos de documentação ou de um único serviço não consomem minutos de runner à toa.
  * **Segurança sem pontos cegos:** o grafo transitivo garante que alterações indiretas (como editar `domain/feature_catalog.py`) continuem disparando todos os testes dependentes (`test_phase2_parity.py`, `test_contract_and_coverage.py`), enquanto o `push` na `main` mantém a checagem completa de `>= 80%` de cobertura de ramos.
