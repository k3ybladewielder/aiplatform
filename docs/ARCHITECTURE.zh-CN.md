> **语言 / Language / Idioma:** [English](ARCHITECTURE.md) | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | **简体中文 (ZH-CN)**

# 平台架构 —— `aiplatform`（从业务到硬件）

> 本文档从最简洁、抽象的视角出发，逐步深入到代码、内存与处理器的内部细节，全面解析虚构金融科技公司 **XYZ**（支付、信贷与数字账户 Fintech）的人工智能（AI）与机器学习运维（MLOps）平台架构。

---

## 第一层 —— 高管视角：平台是什么？谁在使用它？

试想一家拥有数十个技术研发团队（*squads*）的金融科技公司。若没有统一的中心平台，每个团队都必须从零搭建自己的数据处理脚本、模型推理服务以及大语言模型（**Large Language Models — LLMs**）集成链路。这不仅会导致研发效率低下，还会引发生产环境中的静默错误与安全隐患。

`aiplatform` 平台通过将**三类内部使用方（tenants，租户）**集中到一套共享且相互隔离的基础设施中，解决了上述问题：

1. **`payments_fraud`（支付反欺诈）：** 在银行卡或 Pix 支付过程中，以**毫秒级**延迟判断当前交易是正常消费还是欺诈行为。
2. **`credit_risk`（信贷风控）：** 评估个人客户（PF）与企业客户（PJ）的授信资格及信用额度。
3. **`internal_ops_agent`（内部运营助手）：** 协助后台运营与对账人员排查清结算资金流向并发起争议处理，同时通过严格的安全规则防止任何人员越权访问工具或敏感数据。

```mermaid
flowchart LR
    A["支付 / 信贷\n内部运营分析师"] --> B["Control Plane\n(TypeScript)"]
    B -->|"同步 ML\n(反欺诈 / 信贷)"| C["ML Engine\n(Python + ONNX)"]
    B -->|"内部智能体\n(RBAC + Guardrails)"| D["安全网关\n(MCP + Model)"]
    C --> E["内存特征库\nFeature Store (SoA)"]
    C --> F["漂移监控\n(RMSP 12 个区域)"]
```

---

## 第二层 —— 为什么拆分为两个服务？（TypeScript `control-plane` + Python `ml-engine`）

平台划分为两个通过显式契约（`contracts/prediction.schema.json`）通信的服务，每个服务均选用最擅长该领域的技术栈：

| 服务 | 开发语言 | 核心职责 | 为什么选择该语言？ |
| :--- | :--- | :--- | :--- |
| **`services/control-plane`** | **TypeScript** (`strict: true`) | 统一入口网关、权限控制（**Role-Based Access Control — RBAC**）、部署状态机（*Shadow/Canary/Rollback*）、**巴西通用数据保护法（LGPD）**安全护栏（*guardrails*）及智能体网关。 | 强类型系统可在编译期拦截非法状态转换，同时拥有成熟的 API 生态、JSON Schema 校验（`Zod`）与形式化验证工具（`@ts-model-checker/core`）。 |
| **`services/ml-engine`** | **Python 3.10** (`uv`) | 批量数据生成与处理、特征计算（*features*）、模型训练（`scikit-learn`）、**ONNX (Open Neural Network Exchange)** 导出、低延迟推理及并行数据漂移计算。 | 数据科学与机器学习领域的主流生态（**Polars**、**DuckDB**、**NumPy**、**Numba**、**ONNX Runtime**）。 |

### 双方如何避免通信结构错配（*Schema Drift*）
两个服务不各自发明输入校验规则，而是共同遵守唯一的契约文件 [prediction.schema.json](../contracts/prediction.schema.json)：
* **TypeScript** 侧使用 `Zod` 校验入参。
* **Python** 侧在 `FastAPI` 边界（`effects/api.py`）使用 `Pydantic` 校验入参。
* 只要缺少必填字段或传入不存在的 `tenant_id`，请求在触及模型之前就会被立即拦截。

---

## 第三层 —— 平台核心流程（时序图与状态机）

### 3.1 同步预测链路（`< 50 ms p99`）与分段延迟预算
当发生支付或信贷申请时，请求必须在严格的时间预算内穿过整条链路（**服务等级协议 SLA** 为 `p99 < 50 ms`，即 99% 的请求需在 50 毫秒内返回响应）：

```mermaid
sequenceDiagram
    autonumber
    participant App as "客户端\n(结账 / 信贷)"
    participant CP as "Control Plane TS\n(<= 8 ms)"
    participant IPC as "本地 IPC\n(<= 3 ms)"
    participant ML as "ML Worker Python\n(<= 10 ms)"
    participant FS as "Feature Store\n(SoA)"
    participant ORT as "ONNX Runtime\n(CPU)"

    App->>CP: POST /predict (tenant, entity, zone)
    CP->>CP: 按哈希 Canary 路由 (request_id)
    CP->>IPC: 负载 (prediction.schema.json)
    IPC->>ML: FastAPI (PredictionRequest)
    ML->>FS: get_features(entity_id, ts)
    FS-->>ML: float32 向量 (24h / 7d)
    ML->>ORT: predict_one(float32 缓冲区)
    ORT-->>ML: 风险分 [0.0 .. 1.0]
    ML-->>CP: PredictionResponse
    CP-->>App: 响应 (< 50 ms p99)
```

### 3.2 受控的模型生命周期（防止不安全上线）
任何模型都不会直接从数据科学家的 Notebook 推送给真实客户。在 [lifecycle.ts](../services/control-plane/src/domain/lifecycle.ts) 模块中，每个阶段都对应一个独立的 TypeScript 类型——试图跳过阶段的代码**根本无法通过编译**：

```mermaid
stateDiagram-v2
    [*] --> Draft: 训练完成
    Draft --> Validated: ModelCard (AUC > 0.5)
    Validated --> Shadow: 流量镜像
    Shadow --> Canary: p99 < 50ms 且特征一致
    Canary --> Production: 审批通过
    Shadow --> RolledBack: SLA 超标 / 严重漂移
    Canary --> RolledBack: SLA 超标 / 严重漂移
    Production --> RolledBack: SLA 超标 / 严重漂移
```

### 3.3 内部运营助手的安全流程（`internal_ops_agent`）
内部员工通过智能助手查询清结算记录或发起争议单。安全策略遵循 **Default-Deny**（默认拒绝：未经明确授权的操作一律禁止）：

```mermaid
flowchart TD
    U["内部运营分析师\n发送提示词"] --> G["安全护栏\n(guardrails.ts)"]
    G -->|"Prompt Injection"| B1["立即拦截"]
    G -->|"安全文本"| R["LGPD PII 脱敏\n(CPF, CNPJ, Pix)"]
    R --> MG["Model Gateway\n(FinOps 余额 >= 0)"]
    MG --> RBAC["RBAC Gate\n(rbac.ts)"]
    RBAC -->|"无权限"| B2["拒绝访问\n(RBAC_DENIED)"]
    RBAC -->|"AuthorizedToolCall"| MCP["MCP Gateway\n(Zod 校验 + 执行)"]
```

---

## 第四层 —— 代码内部的工程范式

为了保证代码行为可预测、易于测试且在普通硬件上也能高速运行，我们结合使用了三种互补的工程范式：

1. **面向数据编程（DOP）—— 应用于 Python 数据流水线：**
   * **`domain/`**：仅存放纯定义（常量、Schema 契约、`FeatureSpec`、`Result`）。**零磁盘读取与零网络访问。**
   * **`transformations/`**：无副作用的纯函数，接收数据并返回新数据（`LazyFrame -> LazyFrame`），例如 [silver.py](../services/ml-engine/src/aiplatform_ml/transformations/silver.py) 中的 `bronze_to_silver` 和 [features.py](../services/ml-engine/src/aiplatform_ml/transformations/features.py) 中的 `compute_offline_features_exact`。
   * **`effects/`**：唯一被允许读写 Parquet 文件、查询 DuckDB 或暴露 HTTP API 的层（`io.py`、`simulator_io.py`、`trainer.py`、`api.py`）。
   * 上述分层边界由 `import-linter` 工具自动强制校验（若有人在 `domain/` 中引入 `effects` 或 `pandas`，构建会直接失败）。

2. **面向定理编程（TOP）—— 应用于契约与治理逻辑：**
   * 在编写实现前先定义系统不变量（例如：*FinOps 预算余额永不为负*、*运营分析师永不可审批信贷额度*、*在线特征向量与离线特征向量误差在 `1e-5` 以内*）。
   * 在 TypeScript 中，我们采用**能力令牌（capability tokens）**（`AuthorizedToolCall`）以及基于 `@ts-model-checker/core`（`verifySpec`）的**形式化模型检验**，无需手工编写大量模拟用户即可在数学上穷举 RBAC 协议的所有可达状态，并通过 `validateExecutionTrace()` 审计真实执行日志。

3. **面向数据设计（DOD）—— 应用于核心热路径（`engine/`）：**
   * 不同于传统面向对象编程（大量离散对象散落在 RAM 堆中），`engine/` 核心采用 **Structure of Arrays (SoA)** 布局：将数值数据紧凑地组织为连续内存数组（`float32`、`int64`、`uint8`）。

---

## 第五层 —— 底层细节：内存、L3 缓存与处理器

本项目针对 [MACHINE.md](../.docs/MACHINE.md) 中记录的本地硬件环境进行了深度优化：**Intel Core i5-1235U**（12 线程，L3 缓存 `12 MiB`）与 **`~5–7 GiB` 可用内存**，且无独立 GPU。

* **为什么禁用 `pandas`：** `pandas` 会创建大量笨重的 Python 对象并产生隐式内存拷贝，导致 RAM 占用成倍放大。因此我们采用 **Polars**（基于 Rust 的列式引擎，支持惰性计算与流式执行 *streaming*）、**DuckDB** 以及 **`zstd` 压缩的 Parquet**。
* **基于 SoA 的在线特征库（`engine/feature_store_soa.py`）：** 在 `threading.Lock` 保护下，将数值历史数据按 `tenant_id` 分区存储于连续的 `float32`/`int64` 矩阵中，并返回安全的缓冲区副本。
* **`ONNX Runtime` 推理（`engine/inference_ort.py`）：** `HistGradientBoostingClassifier` 模型被编译为轻量级 `.onnx` 计算图，在 C++ 运行时中复用预分配输入缓冲区执行（`intra_op_num_threads=2`），并直接从经过 `SHA-256` 校验的字节流中加载。
* **并行漂移监控（`engine/drift_kernels.py`）：** 使用 **Numba** 的 `@njit(parallel=True)`（在 12 线程上编译为原生机器码）计算**大圣保罗都会区（RMSP）12 个区域**的**群体稳定性指标（PSI）**。12 个区域的直方图总大小（`12 × 10 × float32 = 480 bytes`）可完整驻留在处理器的 L1/L2/L3 缓存中，避免缓慢的主内存往返访问。
