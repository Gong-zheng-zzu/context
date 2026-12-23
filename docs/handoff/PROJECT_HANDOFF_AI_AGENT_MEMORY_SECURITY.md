  
  # 忆安项目交接说明：AI Agent 记忆安全治理平台

> 本文供新的 AI 模型、协作 Agent 或开发者快速理解 context-keeper-main。状态必须以代码、测试和可追溯运行产物为准，不以 PPT 宣传语为准。

## 1. 项目定位

项目公开名称：忆安：AI Agent 记忆安全治理平台。

核心问题是 Agent 长期记忆的生命周期安全，而不是普通聊天生成：

- 写入：记忆投毒、间接提示注入、凭证/PII 泄露、长期潜伏触发；
- 检索：跨租户、跨工作区、跨会话越权和来源不可解释；
- 输出：检索证据或生成回答再次泄露敏感内容；
- 删除：逻辑删除不彻底、删除后仍可检索、无法提供审计证明；
- 多模态：图像、音频绕过文本安全网关。

公开主链：

~~~text
Agent 输入
 -> ASDF-S / CASIA / PCCM-S 威胁识别
 -> JWT 派生的租户/工作区/会话隔离
 -> 记忆写入与 provenance
 -> 向量 / BM25 / 图谱候选检索
 -> RRF 来源审计与风险重排
 -> 输出脱敏
 -> 用户/会话跨存储删除验证
~~~

养老、护理、老人、护工、医生和家属相关内容只作为 legacy 兼容层或验证数据集，不是公开产品背景，也不得与通用 Agent 正式成绩混算。

## 2. 代码地图

| 目录/文件 | 作用 |
| --- | --- |
| cmd/server/ | HTTP/STDIO 服务启动和路由注册 |
| internal/api/ | JWT 保护的主链 API、删除证明、审计查询、多模态入口 |
| internal/security/ | ASDF、CASIA/PCCM-S、PII/凭证检测、Agent 威胁检测 |
| internal/models/memory_envelope.go | 通用 MemoryEnvelope 数据契约 |
| internal/services/llm_driven_context_service.go | 记忆读写、评测检索路径和兼容 RRF |
| internal/services/rrf_fusion.go | RRF 融合、来源状态和降级元数据 |
| internal/engines/bm25/ | 进程内、租户范围 BM25 索引 |
| internal/engines/memory_subgraph/ | Ge/Gs/Gc 进程内证据子图 |
| internal/engines/multi_dimensional_retrieval/knowledge/ | Neo4j/knowledge 适配器，尚不是正式 2-hop 证据接口 |
| internal/multimodal/ | 图像脱敏、音频隐私分析和可选本地 ASR |
| internal/store/session_store.go | 会话、附件衍生物和本地缓存生命周期 |
| internal/services/session_deletion_service.go | Qdrant/Neo4j/Timescale/BM25/附件删除验证 |
| internal/services/audit_chain.go | 应用层 append-only 哈希链；不是法律意义的不可篡改 |
| web/competition_console.html | AI Agent 记忆安全比赛控制台 |
| experiments/ | 数据、评测脚本、训练准备和运行产物 |
| docs/competition/ | 比赛定位、实验协议、可信边界和材料 |

## 3. 当前能力状态

### 已接入主链，但必须在 Docker/Linux 复测

- POST /api/v1/memory/ingest
  - 服务端从 JWT 派生用户、租户、工作区和会话；客户端 scope 不能覆盖。
  - 运行 Agent 威胁检测、ASDF 审计、CASIA/PCCM-S profile 和敏感内容脱敏。
  - 默认只分析；只有显式 persist=true 才写入。
  - 写入前要求持久审计链可用，成功写入后可同步 BM25。

- POST /api/v1/memory/retrieve
  - 只允许当前用户拥有的已存在会话。
  - 返回候选、来源状态、排名、分数、融合模式和延迟。
  - 返回前再次脱敏；脱敏失败时不披露内容。
  - legacy knowledge/timeline 不能被改名宣传为已完成 graph_2hop。

- DELETE /api/sessions/:session_id?dry_run=true|false
  - 已有 Qdrant、Neo4j、TimescaleDB、BM25、会话文件/缓存和脱敏图片衍生物级联路径。
  - 返回 verification_id、scope_sha256、evidence_sha256、删除探针和幂等状态。
  - 公开称谓只能是“用户/会话跨存储删除验证”。

- GET /api/v1/audit/traces/:trace_id、GET /api/v1/audit/verify
  - trace 是有界进程内展示缓存；持久证据是应用层哈希链。
  - 不返回原文、JWT、密钥、Prompt 或凭证。

### 受控原型或待评测

- GET /api/v1/evidence/graph：owner-scoped 进程内图快照；episode 原文只返回 content_sha256，响应标注 controlled_prototype。
- BM25：已接入写入和删除，但为进程内索引，重启后需从受信写入重建。
- 图像：/api/v1/multimodal/image/deidentify 和 /image/deidentify-ingest 只允许原图内存处理，可保存的只有脱敏 PNG 衍生物；正式多模态数据门禁未完成。
- 音频：/audio/privacy-analysis 只处理有界 PCM16，不返回或保存原始 PCM。
- ASR：/audio/transcribe-ingest 通过 WHISPER_ASR_COMMAND stdin 调用本地 ASR；未配置必须返回 asr_unavailable，只有转写文本和音频哈希进入记忆链。
- 冷热分层、持久化三维子图、研究 Agent、模型级遗忘和正式多模态指标均为受控扩展。

### 明确未完成，不能宣传

- Neo4j 可审计真实 2-hop BFS：当前 graph_2hop 主要是兼容元数据，没有完整路径节点/边/provenance/隔离门禁。
- Qwen/Ollama 参数级机器遗忘：接口返回 model_unlearning_not_run；现有向量级投影/DP 不是模型参数遗忘。
- O-M-P-R：历史严格 Tuple F1 约 0.513、平均延迟约 10.6s，不是当前达标成绩。
- RRF 正式提升：仍有进程内 BM25、legacy 来源和 auto_derived_unreviewed 查询/真值，不能写成正式 MRR/Recall 提升。
- 安全防御率、PII F1、误伤率：正式 manifest、复核、冻结测试集和 Linux 证据不完整时不能写成正式成绩。
- 禁止无证据宣传“司法级不可篡改”“物理级机器遗忘”“不可恢复”“100% 私有化”“已达到 95%/99%”。

## 4. 当前问题优先级

### P0：发布阻塞

1. Docker/Linux 全量门禁尚未在当前改动上完成；Windows API 测试受 CGO/ONNX Runtime 编译限制。
2. 安全 manifest 仍存在 template_only；RRF 仍存在 auto_derived_unreviewed；因果冻结测试集和双人复核证据未形成正式成绩。
3. graph_2hop 主张和真实实现不一致，必须实现真实 Neo4j 路径或继续标为原型。
4. 角色契约不一致：审计验证接受 evaluator/security_auditor，模型遗忘接受 evaluation，旧 JWT 有效角色集合又主要是护理角色；需要统一签发、校验和接口测试。

### P1：影响说服力和可复现性

5. BM25 为进程内索引，必须补重启恢复、种子一致性和故障降级实验。
6. 删除控制作用域保留结果仍需服务端化；前端探针不能替代后端证明。
7. 因果需要多候选 O-M-P-R、span/rune 校验、否定/时序校验、限时模型裁决、规则回退和 abstain，并绑定冻结测试集。
8. 多模态需要 Linux/浏览器回归：原图不泄露、ASR 不可用显示失败、启发式方法显式降级。
9. 工作区有大量历史修改和未跟踪文件，必须分阶段提交；只能清理本轮新建临时文件。

### P2：主链稳定后再做

10. 持久化 Neo4j 图路径和社区摘要。
11. QLoRA 因果适配、forget/retain/holdout 和模型遗忘 worker。
12. 离线研究 Agent、更多多模态数据集、冷热分层容量基准。

## 5. 推荐未来规划

### 阶段一：契约和发布阻塞

- 统一 admin、evaluator、security_auditor 角色，兼容旧角色但不授予评测权限。
- 所有主链响应统一 trace_id、阶段、状态、耗时、审计哈希和降级原因。
- 补齐跨租户/跨工作区/跨会话读写检索删除集成测试。
- 在 Docker Linux 执行完整门禁并保存日志、镜像和配置指纹。

### 阶段二：真实图谱路径

- 新增 tenant/workspace/owner-scoped 的 Neo4j 最多 2-hop BFS。
- 返回路径节点、边、长度、来源 doc_id、provenance 和单路延迟。
- 图谱不可用时只能返回 compatibility_only、rrf_2_sources、vector_only_fallback 或 no_evidence。
- 添加重复 doc_id、跨租户、超时、空图谱和路径注入测试。

### 阶段三：正式评测

- 安全：attacks、benign、ambiguous 三组独立 SHA-256，双人复核和仲裁。
- 因果：600/100/100 train/dev/frozen test，保存字段 span、否定、时序、候选、abstain 和延迟。
- RRF：同语料、同清理流程、人工冻结 300 至 500 条查询；向量、过滤、RRF 独立运行。
- 删除：目标/控制作用域、四类存储、检索探针、幂等和证明链分开统计。
- 报告绑定数据集哈希、配置指纹、模型/Prompt 版本、容器、随机种子、运行时间和 trace。

### 阶段四：演示和页面

- 控制台六阶段时间线：威胁识别、记忆写入、证据图/隔离存储、三路检索、输出脱敏、删除证明。
- live 只显示真实结果；offline_fixture 禁止联网、模型调用、写入、检索和删除。
- 每张能力卡显示实现方式、证据等级、trace、版本、延迟和降级原因。
- 浏览器验证桌面/移动端无重叠、失败状态不伪装成功、无固定百分比/时间戳/密钥。

### 阶段五：比赛材料

- PPT、策划书、README、视频脚本只使用 已接入主链、受控原型、待评测。
- 历史指标单列为问题基线，不能和当前成绩混排。
- Docker Linux 完成后才生成 JSON/CSV/HTML 正式报告。
- 分阶段 commit；不提交 .env、令牌、模型权重、LoRA adapter、真实护理/用户记忆或运行密钥。

## 6. 发布门禁

~~~text
go mod verify
go vet -tags http ./...
go test -tags http ./...
python -m unittest discover -s experiments/scripts -p "test_*.py"
python -m unittest discover -s experiments/training -p "test_*.py"
docker compose config --quiet
docker compose build context-keeper
python experiments/scripts/smoke_test.py --mode fixture
python experiments/scripts/smoke_test.py --mode live
python experiments/scripts/release_guard.py
~~~

已知通过的专项检查：

- go test ./internal/store
- go test ./internal/multimodal/audio
- go test ./internal/engines/memory_subgraph
- go test ./internal/engines/bm25
- git diff --check

API 全包测试在 Windows 上仍受 runtime/cgo/ONNX Runtime 构建阻塞，必须在 Docker Linux 复核。

## 7. 给新模型的直接工作指令

1. 先读取本文件、README.md、docs/competition/ai-agent-memory-security.md、docs/competition/PPT功能落地矩阵-20261009.md 和 docs/competition/PPT实验部分可信性审查报告-20261011.md。
2. 先运行 git status --short，保留所有已有用户改动；禁止 git reset --hard、git clean、覆盖文件或 git add .。
3. 先验证 Docker/Linux 和路由契约，再改算法；不要先修改 PPT 数字。
4. 每个阶段先补测试，再改代码，再跑专项门禁，再独立 commit，并记录产物路径。
5. 模型、数据库或 ASR 不可用时必须返回真实失败/降级状态，不能生成静态成功值。
6. 任何新指标都必须能回到 JSON/CSV/HTML、数据集哈希和 trace，否则只能写“待评测”。
7. 本轮创建的临时文件放入专用临时目录并在完成后清理；不要删除之前已有的 _tmp_docxskill/、playground-output/ 等用户文件。

## 8. 最终目标

比赛版本的目标不是把所有 PPT 概念伪装成完成，而是完成一条现场可操作、失败可见、来源可审计、删除可验证的 Agent 记忆安全主链：

~~~text
写入威胁证据真实 -> 作用域不可伪造 -> 检索来源可解释
-> 输出不泄露 -> 删除前后可探针 -> 证明哈希可复核
~~~

只有主链和正式证据门禁稳定后，才扩展模型级遗忘、持久三维图谱、更多多模态和研究 Agent。

