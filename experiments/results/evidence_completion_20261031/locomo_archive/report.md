# LoCoMo 归档结果协议审计

本次仅重新统计归档的二值命中标记，没有调用 live API，也没有重跑检索。结果不具备正式报告资格。

| 切片 | 查询数 | 系统命中 | BM25 命中 | 系统 Hit@5 | BM25 Hit@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 旧口径混合全部类别 | 495 | 307 | 252 | 0.6202 | 0.5091 |
| 有答案类别 1–4 | 383 | 240 | 187 | 0.6266 | 0.4883 |
| 无答案/对抗类别 5，单列 | 112 | 67 | 65 | 0.5982 | 0.5804 |

## 配对与不确定性

类别 1–4 的归档标记中，系统独中 65 条、BM25 独中 12 条；精确 McNemar 双侧 p=5.9177146e-10。同会话内问题不独立，该 p 值仅作原协议的参考统计，不能作为外部泛化证据。
按会话聚类 bootstrap：3 个会话，10000 次，seed=20261031，差值 95% 区间（百分点）=[10.666666666666668, 17.105263157894736]。仅 3 个群组，区间必须视为探索性结果。

## 真值与来源缺口

含分号合并 evidence 的查询：1；拆分后仍无法映射到当前语料的查询：0。本审计不在缺少排名列表的情况下猜测修复后的命中。
逐数组长度、二值和来源类别序列已校验；归档没有逐题 ID，因此无法证明当时的完整查询顺序与版本。

- No raw ranked document IDs: cannot independently rescore hit/MRR/Recall/nDCG, deduplicate, or check top-k filtering.
- No archived query IDs or dataset hash: category alignment does not prove original question order or source version.
- No runner_provenance, model/container/config fingerprints, trace IDs or source statuses: cannot claim current three-source RRF.
- Legacy runner requests 30, filters unmapped contexts, then takes 5; unknown documents may be replaced by lower ranks.
- System uses security-filtered stored content while BM25 uses raw original turns; same-content fairness is not recorded.
- Compound gold evidence was not split by the legacy runner; this audit diagnoses it but cannot correct hits without ranks.
- Only three archived conversations are available; clustered intervals are exploratory and do not establish benchmark-wide significance.
- Category 5 is an adversarial/unanswerable set; retrieving its cited context is not successful answering or correct refusal.
- This audit does not validate source licensing, annotation quality, insertion/deletion behavior, or any new live service result.

## 结论

`cannot_claim_current_rrf`。修复下一轮 runner 的查询 ID、gold 解析、严格 top-k 与来源证据后，需要重新运行同数据同配置的 live 配对实验。
