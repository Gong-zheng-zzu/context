# 证据图表

本目录中的图表由 `experiments/scripts/generate_evidence_charts.py` 从仓库已有运行产物和数据集 manifest 生成。

```powershell
python experiments/scripts/generate_evidence_charts.py
```

`chart_manifest.json` 记录每张图的来源文件、证据等级和限制说明。图表分为三类：

- `受控初步结果`：有运行产物，但尚未满足正式数据门禁；
- `历史问题基线`：用于说明优化动机，不能作为当前比赛成绩；
- `数据资产清单 / 已核对`：展示数据规模或门禁状态，不是性能指标。

目前检索查询仍包含 `auto_derived_unreviewed`，O-M-P-R 扩展集仍为 `synthetic_unreviewed`，安全消融图使用 200 条攻击和 200 条正常样本的受控运行。正式报告必须在人工复核、SHA-256 manifest、配置指纹和完整运行证据齐全后重新生成。
