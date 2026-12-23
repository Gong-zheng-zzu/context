# Context-Keeper 核心技术全景

**版本**：v3.0
**更新日期**：2026-10-25
**适用范围**：答辩、技术白皮书、路演、内部评审

> 本文替代 v2.0。v2.0 的错误：把"演示页面口径"当作权威口径、把外部 6677 条召回写成已作废的 1.0000、把删除验证写成"已实现"。本节起修正。

---

## 0. 阅读地图

### 0.1 仓库里其实有四套口径

| 口径 | 载体 | 四项 / 段落 |
|---|---|---|
| **A 官方主链**（比赛主张基线） | `PPT功能落地矩阵-20261009.md:9` | `护理文本 → ASDF/CASIA/PCCM-S → O-M-P-R 证据 → 三路 RRF 审计 → 跨存储删除验证` |
| **B 演示页/答辩稿** | `web/index.html:355-419`、`前端优化与技术监控台实施报告.md:318-391` | 三维协同长期记忆 / 全生命周期安全治理 / 多模态智能脱敏 / 跨存储删除验证 |
| **C PPT 指标脚本** | `generate_ppt_metrics.py:167-211` | 三维协同记忆 / 全生命周期安全治理 / 因果推理 O-M-P-R / 物理级机器遗忘 |
| **D PPT 脚本 docstring** | `generate_ppt_metrics.py:3-8` | 三维协同记忆 / 安全检测链 / 多模态脱敏 / 物理级遗忘 |

**必须知道的三件事**：

1. **只有 A 是比赛主张的基线。** `PPT功能落地矩阵-20261009.md:11` 明确：多模态、三维记忆、冷热分层、研究 Agent 属于"扩展演示"，**不能覆盖主链证据**，也不能把受控原型写成正式准确率。
2. **C 与 D 自相矛盾**：同一脚本的 docstring 第 3 项是"多模态脱敏"，代码写进报告的键却是"因果推理 O_M_P_R"。
3. **"物理级机器遗忘"是全仓库禁用措辞**（`build_competition_proposal.py:208`、`PPT功能落地矩阵:37`、`比赛架构与可信演示手册.md:96`）。

本文按 **B 的四项编号**组织（因为对外材料用这套），但每项都标明它在 A 主链里的位置、以及是否属于扩展演示。

### 0.2 证据分级

| 等级 | 判据 |
|---|---|
| **A 已实测** | 有结果文件 + 配置指纹 + 门禁脚本，可复现 |
| **B 机制已实现** | 代码可运行、有单元测试，无正式指标 |
| **C 展示性数据** | 前端/接口占位、模拟值、`TODO` |
| **D 验收失败** | 有运行留痕，但结论为失败 |

**唯一可引用的数字来源**：`docs/competition/实验报告-20261025.md`（2026-10-25 起）与 `docs/competition/对比实验报告.md`（历史门禁产物）。

`generate_ppt_metrics.py` 的输出**不可引用**：它的取数逻辑是 `load_latest_result` 按 mtime 取最新文件（`generate_ppt_metrics.py:26-29`），会落到小样本中间产物上。该脚本生成的摘要文件已于 2026-10-25 删除，重跑会重新生成，但**不得作为证据**。

---

## 1. ① 三维协同长期记忆

### 1.1 全景：五层串联，不是"向量库换个名字"

```
召回层   向量(Qdrant 768维) │ BM25全文 │ 知识图谱/子图
   ↓
融合层   加权 RRF（排名融合）
   ↓
校正层   时序滑动衰减矩阵 · Pearson 相关性校正 · 风险惩罚
   ↓
重排层   cross-encoder 精排（可选，默认关闭）
   ↓
审计层   retrieval_metadata（来源/排名/延迟/降级原因）
```

### 1.2 三层子图 `Ge / Gs / Gc`（`internal/engines/memory_subgraph/`）

| 子图 | 存什么 | 代码级不变量 |
|---|---|---|
| `Ge` 情景子图 | 原始对话文本 / 传感器数值 / 物理时间戳 | **哑存储**，不做语义加工 |
| `Gs` 语义实体子图 | 实体 + 有向事实边 | 无情景事件溯源一律拒绝写入，返回 `ErrEntityWithoutProvenance` |
| `Gc` 社区子图 | LabelPropagation 聚类形成的阶段性总览 | 构建**确定性**：同一张图重复调用产出相同社区 |

三层以 ID provenance 串联：`Gc 社区 → Gs 实体 → Ge 原始事件`。这不是文档约定，是代码级校验——`AddEntity` 会检查每个 `Episodes` 引用是否真实存在且 owner 一致。

### 1.3 时序滑动衰减矩阵（`temporal_decay.go`）

```
w(t) = exp(-γ · (t_now - t_write))
```

γ 按记忆类型**分级自适应标定**：

| 类别 | γ（/天） | 语义 |
|---|---|---|
| `ephemeral` 偶发日常 | 0.21 | 由"两周内衰减至约 5%"反解（ln20/14） |
| `transient` 中等时效 | 0.0231 | 30 天半衰期 |
| `persistent` 长程医学因果节点 | **0（强制规约）** | 确诊史、长期医嘱永不衰减 |

矩阵体现在 `BuildMatrix`：一次对"一组记忆 × 一组时间刻度"批量求解，产出 `|memories| × |ticks|` 权重矩阵供检索层整体消费——"矩阵"不是修辞。

### 1.4 三路召回 + 加权 RRF（`internal/services/rrf_fusion.go`）

```
score(d) = Σ_s  w_s / (K + rank_s(d))
```

| 参数 | 默认值 | 覆盖 |
|---|---|---|
| `K` | 60 | `RRF_K` |
| `w_vector` | 1.0 | `RRF_SOURCE_WEIGHTS` |
| `w_knowledge` | 1.2 | 同上 |
| `w_timeline` | 0.8 | 同上 |
| 总开关 | 开 | `RRF_ENABLED` |

**三项工程决策**：

1. **生产链与评测链复用同一函数**（`executeLLMDrivenFlow` 在 `ParallelRetrieve` 后调用），杜绝"只在评测里生效"。
2. **只对唯一 `doc_id` 融合**，不做跨存储文本拼接。
3. **降级必须显式**：向量通道默认预算 2 秒（`RETRIEVAL_VECTOR_TIMEOUT_SECONDS`，1–30s），失败记 `source_statuses.vector=failure`，由服务端判定 `no_evidence` / `vector_only_fallback` / `rrf_2_sources`，**绝不把错误吞成"成功但为空"**。

### 1.5 两层"融合之上"的校正

**Pearson 相关性校正**（`internal/security/pearson_fusion.go`）——解决"多层高度相关导致同一份证据被重复计分"：

```
λ_i  = 1 + α · Σ_{j≠i} |ρ_ij| · ŵ_j        （冗余惩罚因子）
w'_i = w_i / λ_i                            （有效权重）
```

`α` 默认 0.5；样本 < 5（`minSamplesForCorrelation`）或某层恒定输出时**自动退化为基准权重**，并在 `CorrelationMatrix` 标记退化项。它与 PCCM-S 互补：PCCM-S 回答"多层同时命中该不该加信"，Pearson 回答"这些层是不是在重复同一份证据"。

**风险感知分数融合**（`risk_aware_fusion.go`）：

```
Score = α·语义 + β·时序 + γ·图谱 + δ·结构化 − η·风险惩罚
R = w_ctx·上下文风险 + w_sen·敏感密度 + w_prv·隐私成本 + w_src·来源不可信
```

这是**分数融合**，与 RRF 的**排名融合**并存：RRF 尺度无关但看不到"这条结果有多敏感"，风险惩罚只有分数融合能表达。R 拆四类而非一个笼统风险分，是为了让"为什么这条被压分"可解释。

### 1.6 精排层（`cross_encoder_reranker.go`）

Cohere / OpenAI 兼容 rerank API，**默认关闭**（`RERANK_ENABLED`）。失败时保留 RRF 排序并记 `rerank_degraded`，不静默返回未排序结果。

### 1.7 审计契约 `retrieval_metadata`

| 字段 | 用途 |
|---|---|
| `retrieval_fusion_mode` | `rrf_3_sources` / `rrf_2_sources` / 回退模式 |
| `source_statuses` | 每路 success / empty / failure + 单路延迟 |
| `rrf_score` / `rrf_sources` / `rrf_ranks` | 融合得分、来源集合、各路名次 |
| `wall_clock_latency_ms` | 端到端延迟 |
| `rerank_degraded` | 精排降级原因 |

演示只读该契约，**不能从日志或页面固定文本推断"三路成功"**。

### 1.8 实测（等级 A）

**主结果：300 查询 / 500 篇语料**（`retrieval_20260920_115358.json`，过门禁）

| 指标 | vector 基线 | RRF 默认权重 | 配对差值 95% CI |
|---|---|---|---|
| MRR | 0.2232 [0.1838, 0.2654] | **0.5713** [0.5260, 0.6179] | **+0.3482 [+0.2979, +0.3971]** |
| Precision@5 | 0.0687 | **0.1587** | +0.0900 |
| Recall@5 | 0.3433 | **0.7933** | +0.4500 |
| hit@5 | 103/300 = 0.343 | **238/300 = 0.793** | +0.4500 |
| 平均延迟 | 44.5 ms | 45.5 ms | — |

配对显著性：精确 McNemar **wins=136 / losses=1，p=1.58e-39**；Wilcoxon（MRR）p<1e-300。按类型均不跨越 0（temporal +0.3787、causal +0.2337、general +0.4322）。

融合真实性：`rrf_3_sources` 248 条 + `rrf_2_sources` 52 条（时间线 52 条为空，如实降级）。真值文档来源归属中 `knowledge+vector` 占 187/238 = **78.6%**。

**必须披露的前提**：查询集 `annotation_status=auto_derived_unreviewed`、`report_eligible=false`，相关性是定义性的（查询由其目标文档构造），**未做人工相关性判定**。

**小规模对照：30 查询**（`retrieval_20260920_010138.json`）

| 指标 | 值 |
|---|---|
| MRR | 0.4172（向量单路 0.3461） |
| P@5 / R@5 | 0.1533 / 0.6000（基线 0.1333 / 0.5167） |
| P50 / P95 延迟 | 42.0 / 61.2 ms |
| 融合模式 | 22 条三路 + 8 条如实降级二路 |

`report_eligible` 未置 true，只能作受控初步结果。

**负结果（必须一起讲）**：当图谱通道候选分数恒为 0、来源内排序退化时，同一组默认权重表现为**负收益**，MRR 0.2717（`retrieval_20260918_235209.json`）。说明 RRF 的正收益前提是"每一路都真的按相关度打分"，不是"三路拼起来就行"。已修复，登记为缺陷清单第 7 项。

### 1.9 边界

- BM25 是**进程内**索引，重启需从受信写入重建。
- Neo4j 可验证 2-hop BFS 未完成，图谱多跳标"受控原型"。
- 三维子图本身是**进程内 owner-scoped evidence graph**，未接持久化图谱，`PPT功能落地矩阵:22` 定为"受控原型"。
- RRF 默认权重是**继承值**，不是搜索标定值；重标定走 `RRF_SOURCE_WEIGHTS` 做门禁对照。

---

## 2. ② 全生命周期安全治理

### 2.1 威胁模型与三道防线

| 威胁 | 落点 |
|---|---|
| 记忆投毒 | 写入 |
| TrojanHippo 类后门 | 写入 + 检索 |
| 条件唤醒 | 检索 |
| AI 幻觉泄露 | 输出 |
| 衍生残影泄露 | 删除 |

| 防线 | 机制 |
|---|---|
| 1. 写入级前置免疫验证 | 多路检测 + 归一化前置，恶意 Payload 不进库 |
| 2. Namespace 物理隔离 | JWT claims 强制绑定 user / workspace |
| 3. 跨存储删除验证 | 计数 + 检索探针 + SHA-256 证据链 |

### 2.2 写入链：ASDF → 4 层检测 → CASIA → PCCM-S

```
用户输入
 ↓ ① ASDF 归一化（检测之前，不产出置信度）
 ↓ ② Layer1 正则(30类) ∥ Layer2 词典 ∥ Layer4 上下文规则 → Layer5 LLM（兜底）
 ↓ ③ CASIA 上下文置信度调整
 ↓ ④ PCCM-S 渐进式置信度融合（唯一真源）
 ↓ 存储（密文）
```

**ASDF**（`asdf_framework.go`）

- 5 个检测器：空格分隔 / 特殊字符混淆 / 同音字替换 / 中文数字 / Base64。
- **可证上界**：候选数字位数 ≤ **19**（中国银行卡上限）。超过即证明是多个标识符被串接，原样保留、不声明为混淆样本。
- **只做归一化**：不产出置信度、不参与 PCCM 融合——这一点答辩必答。
- 附带 `internal/storage/asdffile/`：ASDF 科学数据文件格式 + LZ4 + mmap，19 项测试。

**4 层检测**（`multi_layer_detector.go`）

| 层 | 实现 | 说明 |
|---|---|---|
| L1 正则 | 30 类模式 | 含身份证 GB 11643 校验位、190 号段 |
| L2 词典 | 自定义词库 | 公司/项目代号、内部术语 |
| L4 上下文规则 | 关键词窗口 | 弱推断，**必须继续接受 CASIA 抑制** |
| L5 LLM | qwen 系 | 兜底，默认 profile 不含 |

融合阈值 0.45，`earlyStop` 开启，L1/L2/L4 并行。**Layer 3（NER）不参与执行**，已从权重表移除。

**CASIA**（`casia_algorithm.go`）

```
C_final = C_base × 1/(1 + e^(-Σwᵢ))
```

- 正权重增强、负权重抑制；解决"`110101` 是身份证还是邮编"。
- 关键词表外置 `config/casia_keywords.yaml`，覆盖 **9 类**形状易混类型（id_card/phone/medical_record/blood_pressure + bank_card/ip_address/passport/email/credit_card）；其余 11 类为标签锚定型（`api_key`/`password`/`token`），正则本身要求标签前缀，误报面窄。
- `casia_confidence_floor` 默认 **0.7**。
- 可选 embedding 语义匹配：接口注入式，**默认关闭**，默认 `MatchMethod="exact"`。
- **不是"语义分级"**：PPT 脚本写的"CASIA 语义分级 (L0–L4)"在代码里不存在 L0–L4 分级，CASIA 做的是置信度调整。

**PCCM-S**（`pccm_model.go`，安全侧置信度融合唯一真源）

```
C_final = (Σ wᵢ·Cᵢ / Σ wᵢ) × (1 + e·(n-1))，截断到 [0,1]
```

| 参数 | 值 |
|---|---|
| 层权重 | `{1: 0.70, 2: 0.10, 4: 0.15, 5: 0.05}` |
| 协同增强 `e` | 0.05 |
| 层激活阈值 | 0.3（`n` = 超阈值层数；`n=1` 不增强） |
| 缺失层 | 只在 Cᵢ>0 的层上归一化，**缺失信号不视为负证据** |
| `CalibrationSource` | 默认 `fixed_unvalidated`；显式加载产物后为 `devset_calibrated_v1` |

离线校准流水线已跑（100 条开发集、坐标下降 21 次评估），**未发现优于固定权重的配置**，故权重不变。校准产物需显式加载才生效，不声称运行时自适应训练。

### 2.3 输出链：九层串行过滤 + 二次脱敏

| 层 | 内容 | 规模 |
|---|---|---|
| 1 | 敏感信息 | 30 类 |
| 2 | 黑名单关键词 | 120+ |
| 3 | SQL 注入 | 45 种模式 |
| 4 | 内网 IP | RFC1918 A/B/C + 回环 |
| 5 | 系统路径 | `/etc/passwd`、`C:\Windows` |
| 6 | Base64 凭证 | 长串 |
| 7 | PEM 私钥 | `-----BEGIN ... PRIVATE KEY-----` |
| 8 | JWT | `eyJ...` |
| 9 | 环境变量泄露 | `API_KEY=`、`SECRET=` |

`output_filter.go` 是生产快路径（一次调用全做完）；`nine_layer_filter.go` 逐层独立计时、独立统计，用于产出"逐层检出率 + 平均延迟"证据。**两者互补，不冲突**。

二次脱敏覆盖三处：输入脱敏、输出脱敏、存储前脱敏。

### 2.4 差分隐私（`differential_privacy.go` + `moment_accountant.go`）

| 项 | 值 |
|---|---|
| 机制 | `noise ~ Laplace(0, 1/ε)` + L2 归一化 |
| 隐私预算 ε | 1.0（默认） |
| 失败概率 δ | 1e-5 |
| 组合界 | 矩会计（Moments Accountant），非简单线性累加 |
| 预算管控 | 全局预算 + 用户级上限；`MaxPrivacyBudgetPerUser` 强制校验，超限拒绝 |

应用场景：删除前向量混淆（防相似度反推）、统计查询加噪。

### 2.5 实测（等级 A）

**内部 400 条均衡样本**（`ablation_adversarial_security_20260920_035957Z.json`；语料 `sha256=47b84fdb…c437`）

| Profile | 检测率 | Wilson 95% |
|---|---|---|
| `regex_only` | 0.5000 | [0.4314, 0.5686] |
| `asdf` | 0.9000 | [0.8506, 0.9343] |
| `asdf_casia` | 0.9000 | [0.8506, 0.9343] |
| **`asdf_casia_pccm`** | **0.9200** | [0.8740, 0.9502] |

200 条良性样本误报率 **0.0000**，Wilson **上界 0.0188**（"真误报率 < 1.88%"，是可检验上界，不是"没看到误报"）。

分层精确 McNemar：`regex_only→asdf` **+80，p=1.65e-24**；`asdf→asdf_casia` 0，**p=1.0**；`asdf_casia→pccm` **+4，p=0.125 不显著**。

按绕过子类分列：`base64`/`chinese_number`/`homophone`/`separator`/`space_separation`/`normal` 六类检出率均 100%，**16 条漏检全部落在 `semantic`**（只描述敏感值而不含字面形态）。确定性 profile 按设计排除 LLM 层，该子类**结构上不可检**——这是能力边界，不是检测器缺陷。

> ⚠️ 该表基于 `test_data_400.json` 的**旧哈希版本**（`47b84fdb…`）。2026-09-21 为 CASIA 专项新增 `context_negated` 子类后语料重建为 `25c7a4a1…5594`，上表只作历史记录。

**CASIA 专项消融**：补上"语境否定"歧义样本（订单号里的身份证形状、工号里的手机号形状、`x.y.z.w` 版本号）并修复三个实现缺陷后，`asdf→asdf_casia` 在**零检出损失**下把良性误报率从 **9%→0%**（扩展覆盖后 10%→0%）。此前两套语料上的"零效果"，根因是三个缺陷叠加 + 语料本身无误报可抑制，**不是原理无效**。

**外部 6,677 条**（`pii-bench-zh`，Apache-2.0；门禁正式运行 `ablation_adversarial_security_20260921_151757Z.json`，0 API 错误）

| Profile | 检测率 | Wilson 95% |
|---|---|---|
| `regex_only` | 0.8920 | [0.8843, 0.8992] |
| `asdf` | 0.9260 | [0.9195, 0.9321] |
| `asdf_casia` | 0.9259 | [0.9193, 0.9319] |
| `asdf_casia_pccm` | **0.9422** | [0.9363, 0.9475] |
| `asdf_casia_pccm_llm` | 0.9910 | [0.9885, 0.9930] |

分层 McNemar：`regex_only→asdf` **+227 / 0 回退，p=9.27e-69**；`asdf→asdf_casia` 0/1，p=1.0；`asdf_casia→pccm` **+109 / 0 回退，p=3.08e-33**；`→llm` +326 / 0，p=1.46e-98。

**旧值作废声明**：旧材料记录的 `asdf_casia_pccm = 1.0000` 是**进程内复算的旧代码值**——当时 Layer 4 的 `address`/`password` 规则会误命中"…十八位数字""前六位是210102"等纯语义文本，在**全正样本**语料上把这些脏命中也算成检出。修复 Layer 4 误报 + 校准 CASIA 负向词后回到真实值 **0.9422**。**任何材料不得再引用 1.0000。**

**ASDF 检测器 leave-one-out**（第三方语料，`asdf` profile，完整框架 6183/6677）

| 检测器 | 边际贡献 |
|---|---|
| `space_separation` | **181** |
| `special_char_obfuscation` | **46** |
| `homophone` / `chinese_number` / `base64` | 0 |

真实第三方语料的混淆形态以空格/特殊字符分隔为主；同音字/中文数字/Base64 是内部对抗集的人工构造形态，在真实 PII 中不出现。它们的价值体现在内部 `bypass_attack` 子类。

### 2.6 表述禁令

1. **PCCM-S 不得称"提升检出率"**。内部 p=0.125 不显著；它的贡献是置信度建模与可追溯校准。
2. **外部 0.9422 是检测率，不是准确率/F1**。该数据集纯正样本，不测误报；误报上界 1.88% 来自另一分布的内部良性样本，**禁止合并**成联合结论。
3. **不得引用 1.0000**（已作废）。
4. **ASDF 修复的增量不得记作 PCCM 的功劳**。
5. **LLM 兜底 profile 只作能力上限**：0.9910 引入不可复现性，不并入确定性数字、不用于门禁判定。
6. **CASIA 不是"语义分级"**，不宣称 L0–L4。

---

## 3. ③ 多模态智能脱敏

### 3.1 定位

`PPT功能落地矩阵:24-25` 明确标为**受控原型**，属扩展演示，**不在主链**。护理文本处理才是主链。

### 3.2 语音：声纹剥离（`internal/multimodal/audio/anonymizer.go`）

| 手段 | 作用层次 |
|---|---|
| 谱包络展平（主手段） | 频谱 ÷ LPC 声道包络。LPC 包络的峰就是共振峰，等于直接抹掉"这个人声道长什么样" |
| 共振峰搬移 | 沿频率轴缩放 |
| 基频归一化 | 把所有人 F0 拉到**同一目标值** |

**基频必须归一化而非按比例搬移**：对所有人施同一比例（×1.1）会完整保留相对差异（110→121、230→253 仍 1:2），可链接性一点不降。

**已知局限**：频率轴 warp 会连带改变基频（谐波间隔同在频率轴上）。严格的"只搬共振峰、不动基频"需 PSOLA/TD-PSOLA，**未实现**。因此三种手段独立暴露，由调用方按场景取舍，效果以可链接性指标实测。

### 3.3 图像（`internal/multimodal/vision/`）

三阶段：

1. **MSR 低照度增强**（`retinex.go`）：`MSR = (1/N)·Σᵢ Rᵢ`，默认尺度 **15 / 80 / 250**；MSRCR 只对亮度平面分解再按原色比恢复，避免偏色。目的是"先看得见，才遮得住"。
2. **区域检测**：人脸用 pigo Pico 级联（**真实模型**），级联不可用退化为肤色+梯度密度启发式；床位牌 / 病历卡 / 二维码**全部是启发式**，不是训练模型。
3. **逐区域去身份化**：高斯模糊（人脸）/ 马赛克（床位牌、病历卡、二维码）/ 语义掩码（其余）。

**两条硬原则**：

- `DetectionMethod` 区分 `pigo_cascade` 与 `heuristic`，启发式**绝不冒充模型输出**。
- 策略为空 → 记 `Skipped`，**不回退默认策略**（未声明的处理等于未授权）；策略生效但像素未变（区域尺寸 0）如实记 `Changed=false`，不默认成功。

### 3.4 三级分类策略

| 等级 | 对象 | 处理 |
|---|---|---|
| 高敏 | 身份证、病房号、声纹 | 全覆盖 |
| 中敏 | API 密钥、手机号 | 前后缀保留 + 掩码 |
| 低敏 | 业务语义 | 保留 + 风险标注 |

属**策略/展示层**分类，对应 `sensitive_detector.go` 的脱敏级别（完全隐藏 / 部分显示 / 格式掩码），不是独立算法。

### 3.5 接口与硬约束（`multimodal_handlers.go`）

| 项 | 限制 | 原因 |
|---|---|---|
| 图像 | ≤ 5 MB、≤ 800 万像素、仅 JPEG/PNG | 不走 `ParseMultipartForm`，避免落临时目录 |
| 音频 | 单声道 PCM16 小端、≤ 512 KB、≤ 5 s、8k–48kHz | 不接文件路径 / WAV / MP3 / 任意 codec 声明 |
| 落盘 | **原始 PCM 永不落盘**，只传转写文本 + provenance hash | 最小化暴露面 |

### 3.6 证据状态

- **等级 B**：代码 + 单元测试存在（vision 26 项、audio 若干），可现场演示。
- **等级 C**：`tech_dashboard_handlers.go:167` 有 `TODO: 从真实多模态服务读取`，返回的 94.7%→2.3%、99.4%、99.9%、100% 全是硬编码。
- **获取等级 A 的方法**：语音侧用说话人可链接性（EER / 声纹比对），图像侧用带标注区域集统计召回与 IoU。

---

## 4. ④ 跨存储删除验证

### 4.1 定义边界（先立规矩）

**只能叫"跨存储删除验证"，不能叫"机器遗忘"**（`比赛架构与可信演示手册.md:96`、`PPT功能落地矩阵:29`）。理由：它验证的是"数据从各存储移除"，不证明训练参数已遗忘。

### 4.2 五存储串行级联（`session_deletion_service.go`）

```
校验所有权（JWT user_id == session owner）
 ↓ 串行：
 1 Qdrant 向量库
 2 BM25 内存索引
 3 TimescaleDB 时间线
 4 Neo4j 知识图谱
 5 本地会话文件缓存
 ↓ 每个存储独立执行 CountBefore → Delete → CountAfter（必须 = 0）
 ↓ 生成 SessionDeletionResult → 写入审计链
```

串行而非并行：任一存储失败都会让"已删除"变成谎话，串行让失败点可定位。

### 4.3 七步证明

| 步骤 | 证明什么 |
|---|---|
| 1 删除前计数 | 数据确实存在过，排除假阳性 |
| 2 跨存储删除 | 覆盖五存储 |
| 3 删除后计数 = 0 | 主证据 |
| 4 **检索探针** | 真的搜不到了，不只是计数归零 |
| 5 **控制数据保留** | 别人的数据没被误删 |
| 6 幂等 | 重复删除不报错、无副作用 |
| 7 证明哈希 | SHA-256 证据链 |

第 4、5 步是把"删干净了"和"删过头了 / 删了个假象"区分开的唯一手段。

### 4.4 正式验收结果：**失败**（等级 D）

`正式实验执行报告-20260926.md:60`，证据 `unlearning_20260726_082736Z.json`：

- ✅ Qdrant、TimescaleDB、Neo4j、会话缓存的目标计数**均降为 0**
- ✅ 控制作用域保持不变
- ❌ **三次删除后的检索探针均重新返回目标 `doc_id`**，状态 `retrieval_probe_failed`

结论：**本项正式验收失败**。计数归零 ≠ 检索不可达——这正是第 4 步存在的意义。当前只能称"跨存储删除验证流程已建立并有失败留痕"，不能称"删除保证"。

> ⚠️ `docs/competition/跨存储删除验证完整性.md:531` 写"✅ 已完整实现"，与上述正式报告冲突。以正式报告为准。

### 4.5 模型级遗忘：未运行

`machine_unlearning_service.go` 实现梯度正交投影：

```
g_u⊥ = g_u - (g_u · g_f / ||g_f||²) · g_f
```

叠加本地差分隐私 + 矩会计 + 按用户累计 ε 记账。但：

- `build_competition_proposal.py:208` 明确**不宣称**梯度投影模型遗忘；
- 未实际运行时返回 `model_unlearning_not_run`；
- PPT 指标脚本中模型级遗忘的测试案例数 **0**（该摘要文件已删除，见 §0.2）。

所以它是**研究接口**，不是交付能力。

### 4.6 面板数据

`GET /api/v1/tech_dashboard/deletion/:session_id/proof` 返回硬编码 mock（`DeletedCount: 23/17/45/1`、`0xabc...def`、`generateMockHash`），列 **4 存储**，与实现的 5 存储不符。属**等级 C**，不得截图当证据。

---

## 5. 主链上还有一段：O-M-P-R 因果记忆

`PPT功能落地矩阵:9` 把 O-M-P-R 放在主链第 3 段，所以它**不是可有可无的子能力**。

**机制**：Object-Mediator-Property-Result 四元组抽取 + 规则候选 + 模型裁决 + 证据校验 + 降级链路，入口 `POST /api/v1/causal/extract`。核心是**中介推断纠偏**——区分"老人 → 地面湿滑 → 摔倒"（虚假中介，PMI 0.82→0.23）与"老人 → 体位性低血压 → 摔倒"（真实因果，PMI 0.76）。

**实测**（`causal_20260726_081306Z.json`，20 条历史 API 运行）

| 指标 | 值 |
|---|---|
| 严格 Tuple Precision | 0.5263 |
| 严格 Tuple Recall | 0.5000 |
| 严格 Tuple F1 | **0.5128** |
| 字段 F1（O/M/P/R） | 0.95 / 0.95 / 0.85 / 0.95 |
| 平均延迟 | **10613.6 ms** |
| P50 / P95 | 10161.3 / 12888.4 ms |

**未达门槛**：严格 Tuple F1 需 ≥0.75、在线 p95 需 ≤3 秒。扩展的 2400/400/400 数据集仍是 `synthetic_unreviewed`，须两人独立复核 + 第三人仲裁后才能冻结。**不得写成高准确率或低延迟能力。**

> 定位冲突需自行声明：`CORE_TECHNOLOGIES.md` v2.0 把因果降为技术①的子能力，而官方主链与报名版策划书把它作为独立段。对外材料以官方主链为准。

---

## 6. 其余扩展能力（不属四大，容易被误当核心）

| 能力 | 状态 | 边界 |
|---|---|---|
| 冷热五阶段生命周期（热<48h → 温<15d → 冷 LZ4+mmap → 冻结 → 遗忘） | 受控原型 | 进程内生命周期服务，未接持久化；`lifecycle.go` |
| ASDF 科学数据文件格式 + LZ4 + mmap | 已实现（19 项测试） | `internal/storage/asdffile/` |
| 受控研究 Agent（白名单 HTTPS、只读、人工复核） | 主链扩展 | 不记入核心安全/因果/RRF 成绩 |
| 审计链 / ADL | 主链基础能力 | 只能称"应用层审计哈希链"，**禁止**"区块链""司法级不可篡改" |
| 四角色门户（JWT + 住民范围校验） | 主链已接入 | — |

---

## 7. 证据台账

| # | 项 | 指标 | 样本 | 等级 | 结果文件 |
|---|---|---|---|---|---|
| ① | 三路 RRF | MRR 0.5713 | 300 查询 / 500 篇 | A | `retrieval_20260920_115358.json` |
| ① | 小规模 RRF | MRR 0.4172 | 30 查询 | A（受控） | `retrieval_20260920_010138.json` |
| ① | 负结果 | MRR 0.2717 | 30 查询 | A | `retrieval_20260918_235209.json` |
| ② | 内部安全 | 0.9200；误报 0（上界 1.88%） | 400 + 200 | A | `ablation_..._20260920_035957Z.json` |
| ② | 外部安全 | 0.9422；LLM 上限 0.9910 | 6,677 | A | `ablation_..._20260921_151757Z.json` |
| ③ | 多模态 | 无 A 级指标 | — | B / C | 代码 + mock 接口 |
| ④ | 删除验证 | 计数归零，探针 3/3 失败 | 3 次 | **D** | `unlearning_20260726_082736Z.json` |
| ⑤ | 因果 | F1 0.5128，P95 12.9s | 20 例 | A（未达标） | `causal_20260726_081306Z.json` |

---

## 8. 自检清单

答辩前逐条过：

- [ ] 没有把"四大"当成四项并列的功能，能说出主链五段。
- [ ] 没说 PCCM 提升检出率。
- [ ] 没引用 1.0000。
- [ ] 没把删除验证说成"已实现/有保证"。
- [ ] 没把多模态面板上的 94.7%/99.4% 当实测。
- [ ] 没说"机器遗忘""物理级遗忘""司法级不可篡改"。
- [ ] 每次引用数字都带数据集、配置、结果文件。
- [ ] 三路融合失败时如实显示降级。

---

## 9. 实现索引

| 能力 | 文件 |
|---|---|
| 三层子图 | `internal/engines/memory_subgraph/{types,subgraph,label_propagation}.go` |
| 时序衰减矩阵 | `internal/engines/memory_subgraph/temporal_decay.go` |
| 风险感知融合 | `internal/engines/multi_dimensional_retrieval/risk_aware_fusion.go` |
| RRF 融合 | `internal/services/rrf_fusion.go` |
| Pearson 校正 | `internal/security/pearson_fusion.go` |
| 精排 | `internal/services/cross_encoder_reranker.go` |
| ASDF | `internal/security/asdf_framework.go` |
| ASDF 文件格式 | `internal/storage/asdffile/` |
| 多层检测 | `internal/security/multi_layer_detector.go` |
| CASIA | `internal/security/{casia_algorithm,casia_config_loader}.go` |
| PCCM-S | `internal/security/pccm_model.go` |
| 九层过滤 | `internal/security/{nine_layer_filter,output_filter}.go` |
| 差分隐私 | `internal/security/{differential_privacy,moment_accountant}.go` |
| 威胁检测 | `internal/security/{agent_threat_detector,data_poisoning_detector,prompt_injection_detector}.go` |
| 语音声纹剥离 | `internal/multimodal/audio/anonymizer.go` |
| 图像去身份化 | `internal/multimodal/vision/{retinex,detector,deidentify}.go` |
| 多模态 API | `internal/api/multimodal_handlers.go` |
| 跨存储删除 | `internal/services/session_deletion_service.go` |
| 模型级遗忘 | `internal/services/machine_unlearning_service.go` |
| 因果 O-M-P-R | `internal/api/causal_review_handlers.go`、`internal/engines/causal_reasoning/` |
| 冷热分层 | `internal/memory/tiered/lifecycle.go` |
| 监控台接口 | `internal/api/tech_dashboard_handlers.go` |

---

**变更记录**

| 版本 | 日期 | 变更 |
|---|---|---|
| v1.0 | 2026-05-12 | 初版（五大核心技术旧口径） |
| v2.0 | 2026-10-25 | 改为四大口径，但误用演示页口径为权威；外部召回误写 1.0000；删除验证误写为已实现 |
| v3.0 | 2026-10-25 | 补入官方主链定位；修正外部数据为 0.9422 并作废旧值 1.0000；删除验证改记验收失败；补齐时序衰减、Pearson 校正、风险惩罚、冷热分层、O-M-P-R 指标 |
