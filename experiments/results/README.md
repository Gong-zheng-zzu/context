# 实验结果目录地图（experiments/results）

本目录汇总历史与当前各阶段实验结果。**为了保持脚本与测试的读取契约，本目录下的文件保持原有平铺/目录结构，不按子类随意搬迁。**

## 为什么不能随意移动或整理 raw 文件

- `experiments/scripts/report_builder.py` 的 `load_latest_results()` 通过 `results/raw/{experiment}_*.json` 的 glob 匹配和文件修改时间挑选最新结果，`formal_evaluation_gate.py` 依赖这一行为。把旧 raw 文件移到子目录或改动其时间戳，会改变门禁选取的输入。
- 部分测试按固定路径读取证据，例如：
  - `test_deletion_v5.py` → `raw/unlearning_20261025_113224Z.json`
  - `test_deletion_v6.py` → `raw/unlearning_20261026_034237Z.json`
  - `test_audit_locomo_archive.py` / `locomo_aggregate.py` → `raw/locomo/conv0{0,1,2}.json`
- `merge_threeway.py` 通过 glob 读取 `raw/threeway_flags_{0,1,2}.jsonl`。

## 子目录分类

| 类别 | 子目录 | 说明 |
| --- | --- | --- |
| 治理演示与门禁批次 | `governance/` | 索引与引用关系见 `governance/README.md` |
| 测试与评测器固定输入 | `raw/`（部分）、`unified_runs/`、`structured_threeway_seed/`、`unlearning_trial_seed/` | 由测试、评测器或 seed 校验脚本直接读取 |
| 当前交付物/图表数据源 | `standard_metrics/`、`robustness/`、`deletion_proof/`、`multimodal/`、`pii_benchmark/`、`pii_benchmark_optimized/`、`figures/proposal/`、`reports/` | 被图表生成、审计脚本或策划书构建脚本读取 |
| 记忆与外部验收证据包 | `memory_governance/`、`evidence_completion_20261031/`、`evidence_acceptance_20261031/` | 被对应接续/验收报告文档引用 |
| PII 逐样本判定 | `pii_decisions/` | 逐样本判定明细；部分阈值/重跑中间文件无外部读取方 |
| 历史运行与清理记录 | `runs/`、`baseline_runs/`、`cleanup/`、`trace/`、`background/`（本地忽略） | 主要是运行清单（manifest）、`.started` 标记与历史 trace；新脚本仍写入这些目录，但旧批次无下游读取方 |
| 历史修改前备份 | `_backup/` | 优化前指标副本与早期策划书 `.docx` 备份；部分被历史报告文档引用追溯 |
| 其他历史小批次/探针输出 | `optimization_compare/`、`validation/`、`real_live_20261025/`、`structured_threeway_seed_500_dryrun/` 等 | 一次性脚本输出，保留用于追溯 |

## 入库与本地文件规则

- 超过 50 MB 的原始消融输出和外部原始 30k JSONL 已被 `.gitignore` 排除，**不入库**；本地磁盘副本供离线实验复用。
- `.log`、`.json.backup`、`__pycache__/`、`demo_runs/`、`competition_runs/` 新运行产物不入库（部分早期已入库文件为历史残留，清理时须先确认无脚本引用）。
- `tier=seed` 或 fixture 结果一律 `claim_eligible=false`，不得替代 `tier=formal` 正式数据集门禁。
