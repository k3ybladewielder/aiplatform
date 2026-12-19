> **Idioma / Language / 语言:** [English](HOW-TO-TEST.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](HOW-TO-TEST.zh-CN.md)

# Guia Completo de Testes — `aiplatform` (Passo a Passo do Zero)

> Este guia foi escrito para quem nunca mexeu no projeto antes. Seguindo os passos abaixo na ordem, você vai **gerar dados simulados, rodar todas as verificações automáticas de código, testar a API no navegador (Swagger UI) e executar a jornada completa ponta a ponta**.

---

## 0. Entendendo os Dois Terminais do Projeto

A plataforma tem dois serviços independentes que ficam dentro da pasta `cases/aiplatform/services/`:
* **`ml-engine` (Python):** gera dados, treina modelos `.onnx`, calcula *features* e detecta *drift*.
* **`control-plane` (TypeScript):** controla regras de acesso (RBAC), ciclo de vida dos modelos, segurança LGPD e roteamento.

Sempre que rodar comandos Python, ative o ambiente virtual (`.venv`) primeiro.

---

## 1. Gerar os Dados Sintéticos da Empresa XYZ (600 mil transações / 1 ano)

Abra um terminal e execute:

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml generate --events 600000
```

**O que isso testa?**
* Cria `600.000` transações simuladas distribuídas em **365 dias** na Grande São Paulo (`12` zonas) e salva em formato **Parquet (`zstd`)** dentro de `../../.data/bronze/` e `../../.data/silver/`.
* Ao final, executa uma consulta **DuckDB** e imprime na tela o total de eventos, ticket médio e taxa de eventos positivos para cada um dos 3 tenants (`payments_fraud`, `credit_risk`, `internal_ops_agent`).

---

## 2. Rodar os Testes Automatizados e Auditorias de Código

### 2.1 Parte Python (`services/ml-engine`)
No mesmo terminal (com `.venv` ativado):

```bash
ruff check src tests
mypy src tests
lint-imports
bandit -r src/ -q
vulture src/ --min-confidence=80
NUMBA_DISABLE_JIT=1 pytest --cov=src --cov-branch --cov-fail-under=80 -v
```

**O que cada comando garante?**
* `ruff check`: verifica formatação, boas práticas e **complexidade ciclomática (`C901 <= 10`)**. Deve mostrar `All checks passed!`.
* `mypy`: verifica tipagem estrita em todos os arquivos. Deve mostrar `Success: no issues found`.
* `lint-imports`: garante que a camada pura de negócio (`domain/` e `transformations/`) **não** importa código de disco/rede (`effects/`) nem `pandas`. Deve mostrar `Contracts: 2 kept, 0 broken`.
* `bandit -r src/`: scanner estático de segurança (SAST) buscando SQL injection, segredos ou funções inseguras. Deve retornar zero alertas.
* `vulture src/`: detecta código morto, imports ou funções não usadas.
* `pytest --cov=src --cov-branch --cov-fail-under=80`: exige **pelo menos 80% de cobertura de ramificações (`if`/`else`)** e executa os **11 testes reais** (incluindo regressão de contrato `prediction.schema.json` e remediações de segurança):
  * **Fase 1 (`test_phase1_silver.py`):** gera dezenas de lotes aleatórios e prova que não há duplicatas nem datas inválidas.
  * **Fase 2 (`test_phase2_parity.py`):** prova que a *Feature Store* online e a offline calculam o **mesmo número** (`1e-4`) em múltiplos tenants e entidades, e comprova que injetar *skew* derruba a qualidade (AUC) do modelo.
  * **Fase 3 (`test_phase3_onnx.py`):** treina um modelo, converte para `.onnx` e valida que a inferência roda em `< 10 ms`.
  * **Fase 4 (`test_phase4_drift.py`):** injeta um choque de fraude apenas na Zona Leste e ABC e prova que o detector acusa *drift* só nessas zonas sem falsos alarmes nas outras 10.
  * **Contratos & Segurança (`test_contract_and_coverage.py`):** valida limites SoA, isolamento cross-tenant, bloqueio de symlinks/traversal e leitura TOCTOU-free de Parquet/ONNX.

### 2.2 Parte TypeScript (`services/control-plane`)
No terminal:

```bash
cd cases/aiplatform/services/control-plane
bun run typecheck
bun run test:cov
```

**O que cada comando garante?**
* `bun run typecheck`: valida que ninguém consegue pular etapas de deploy (`Draft → Validated → Shadow → Canary → Production`) ou chamar ferramentas sem permissão RBAC no código.
* `bun run test:cov`: executa os **13 testes** em 4 arquivos exigindo **>= 80% de cobertura V8** em *statements, branches, functions* e *lines*:
  * `lifecycle.canary.test.ts`: testa promoções, roteamento *Canary* determinístico e *rollback* automático se o tempo passar de `50 ms`.
  * `gateway.security.test.ts`: testa bloqueio de *prompt injection*, mascaramento de CPF/CNPJ/Pix/Cartão (LGPD), proteção linear anti-ReDoS + pós-NFKC, isolamento de sessões entre tenants e garantia de que o saldo FinOps nunca fica negativo.
  * `contracts.top.test.ts`: usa o **`@ts-model-checker/core`** para explorar matematicamente todos os estados possíveis do RBAC e provar que nenhum analista de operações consegue aprovar limites de crédito — **sem precisar criar usuários fictícios**.
  * `e2e.routing.test.ts`: valida sincronia com `contracts/prediction.schema.json` e testa todos os endpoints do Control Plane (`/health`, `/predict`, `/agent/chat`, `/agent/tool`, `404`).

### 2.3 Testes Avançados (Carga HTTP Concorrente & Mutation Testing)
* **Teste de carga HTTP concorrente (`load_http_bench.ts`):** com o `ml-engine` (`8000`) e o `control-plane` (`3000`) rodando, dispara `400` requisições com concorrência `20`:
  ```bash
  cd cases/aiplatform/services/control-plane
  bun run load
  ```
  *(Opcional: para estressar em `386 req/s` constantes por 30s com `k6`, use `k6 run tests/load_k6.js`.)*
* **Teste de mutação (`mutmut`):** injeta defeitos sintáticos no núcleo puro para validar a força das asserções:
  ```bash
  cd cases/aiplatform/services/ml-engine
  source .venv/bin/activate
  mutmut run --paths-to-mutate=src/aiplatform_ml/transformations/validation.py --runner="python -m pytest -x -q tests/test_contract_and_coverage.py"
  mutmut results
  ```
* **Test Impact Analysis — TIA (Rodar testes apenas sobre o código alterado):**
  ```bash
  # Python (grafo de dependências reversas via AST contra origin/main)
  cd cases/aiplatform/services/ml-engine && source .venv/bin/activate
  NUMBA_DISABLE_JIT=1 python scripts/run_tia.py --base origin/main

  # TypeScript (grafo de módulos do Vitest contra origin/main)
  cd cases/aiplatform/services/control-plane
  bun run test:tia
  ```
  *Por que usar TIA?* Em PRs e edições locais rápidas, o TIA pula suítes não afetadas (ex.: não roda testes Python quando apenas `docs/` mudam), mantendo execução automática de dependentes transitivos e fallback para a suíte completa quando `contracts/prediction.schema.json` ou manifestos mudam.

---

## 3. Rodar o Benchmark de Velocidade e Memória

Para medir a velocidade real do motor ONNX e do cálculo paralelo de *drift*:

```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
python tests/bench_engine.py
```

Ele imprime:
* `ONLINE_SAMPLES=5000` com `p50`, `p95`, `p99` (em milissegundos) e requisições por segundo (`rps`).
* `DRIFT_SAMPLES=1000000` com o tempo em ms para calcular o PSI em `1.000.000` de transações nas 12 zonas.
* `XYZ_200M_MO` com a comparação frente à escala de **200 milhões/mês**.
* `PEAK_RSS_MB` com o pico real de memória RAM usado pelo processo.

---

## 4. Testar no Navegador via Swagger UI (API Python Ao Vivo)

**Passo 1:** Suba o servidor Python em um terminal:
```bash
cd cases/aiplatform/services/ml-engine
source .venv/bin/activate
aiplatform-ml serve --host 127.0.0.1 --port 8000
```
*(Na primeira vez, ele treina e exporta automaticamente os arquivos `.onnx` para `.data/registry/`.)*

**Passo 2:** Abra no navegador: **`http://127.0.0.1:8000/docs`**

**Passo 3 — Testando uma predição válida:**
1. Clique em **`POST /predict`** → botão **`Try it out`**.
2. Cole o JSON abaixo no corpo da requisição e clique em **`Execute`**:
   ```json
   {
     "request_id": "teste-001",
     "tenant_id": "payments_fraud",
     "entity_id": 42,
     "zone_id": 0,
     "timestamp_epoch_ms": 1735689600000,
     "features": [1.0, 2.5, 1.8]
   }
   ```
3. Você verá resposta **`200 OK`** com o `score` de risco entre `0.0` e `1.0` calculado pelo modelo `.onnx`.

**Passo 4 — Testando o bloqueio de contrato (erro esperado `422`):**
* Troque `"zone_id": 0` para `"zone_id": 99` (fora das `0..11` zonas) ou `"tenant_id": "internal_ops_agent"` e clique em **`Execute`**. A API recusa na hora com **`422 Unprocessable Entity`**.

---

## 5. Testar a Jornada Completa Ponta a Ponta (`Control Plane` + `ML Engine`)

Com o **Terminal 1** ainda rodando `aiplatform-ml serve`, abra um **Terminal 2**:

```bash
cd cases/aiplatform/services/control-plane
bun run demo
```

Você verá no terminal, em tempo real:
1. **`[1] Lifecycle FSM`:** promoção `Draft → Production`, roteamento *Canary* e chamada HTTP real para o servidor Python (`worker_http=true`) exibindo *score* e latência em ms.
2. **`[2] Experimento Training/Serving Skew`:** comparação entre o *score* limpo e o *score* distorcido quando enviamos `-1.0` (simulando erro de preenchimento de nulos).
3. **`[3] Monitor de Drift Regional`:** choque simulado na Zona Leste (`zoneId=1`, `PSI = 0.41`) disparando **rollback automático** (`RolledBack`).
4. **`[4] Agente Interno (`internal_ops_agent`)`:**
   * Ferramenta `get_merchant_settlement` → **PERMITIDA**.
   * Ferramenta `approve_credit_limit` → **BLOQUEADA (`RBAC_DENIED`)**.
   * Leitura de sessão de outro tenant → **BLOQUEADA (`CROSS_TENANT_CONTEXT_DENIED`)**.
   * CPF e e-mail Pix → **REDIGIDOS (`[REDACTED_CPF]`, `[REDACTED_PIX_EMAIL]`)**.
   * Tentativa de *prompt injection* → **BLOQUEADA (`PROMPT_INJECTION_DETECTED`)**.

### Bônus: Testar o Servidor HTTP do Control Plane via `curl`
Se quiser subir o próprio Control Plane como servidor HTTP (na porta `3000`, conversando com o Python na `8000`), rode no **Terminal 2**:
```bash
cd cases/aiplatform/services/control-plane
AGENT_AUTH_TOKENS_JSON='{"dev-ops-token":{"tenantId":"internal_ops_agent","role":"ops_analyst"}}' bun run start
```
E em um **Terminal 3**, teste os endpoints diretamente:
```bash
# Predição passando pelo Control Plane (TS) -> ML Worker (Python ONNX)
curl -s -X POST http://127.0.0.1:3000/predict \
  -H "content-type: application/json" \
  -d '{"request_id":"r1","tenant_id":"payments_fraud","entity_id":10,"zone_id":1,"timestamp_epoch_ms":1735689600000,"features":[1.2,3.0,2.1]}'

# Agente interno com máscara LGPD (requer token Bearer)
curl -s -X POST http://127.0.0.1:3000/agent/chat \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"prompt":"Checar CPF 123.456.789-00"}'

# Tentativa bloqueada por RBAC Default-Deny (retorna HTTP 403)
curl -i -s -X POST http://127.0.0.1:3000/agent/tool \
  -H "content-type: application/json" \
  -H "authorization: Bearer dev-ops-token" \
  -d '{"tool":"approve_credit_limit","args":{"customerId":1,"limitBrl":5000}}'
```
