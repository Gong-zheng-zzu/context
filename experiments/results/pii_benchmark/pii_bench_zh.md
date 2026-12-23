# PII 检测对照实验：pii_bench_zh

样本量：6677（纯正样本）

| 方法 | 检出数 | 检出率 | Wilson 95% |
|---|---|---|---|
| regex_naive | 6593/6677 | 0.9874 | [0.9845, 0.9898] |
| regex_keyword | 6664/6677 | 0.9981 | [0.9967, 0.9989] |
| regex_only | 5956/6677 | 0.8920 | [0.8843, 0.8992] |
| asdf | 6183/6677 | 0.9260 | [0.9195, 0.9321] |
| asdf_casia | 6182/6677 | 0.9259 | [0.9193, 0.9319] |
| asdf_casia_pccm | 6291/6677 | 0.9422 | [0.9363, 0.9475] |

| 配对比较 | 新增检出 | 回退 | 双侧精确 p |
|---|---|---|---|
| regex_naive -> asdf_casia_pccm | 84 | 386 | 2.68e-47 |
| regex_keyword -> asdf_casia_pccm | 13 | 386 | 1.37e-96 |

## 分类型检出率

| 方法 | 类型 | 检出/总数 | 检出率 |
|---|---|---|---|
| regex_naive | id_card | 2250/2334 | 0.9640 |
| regex_naive | phone | 5991/5991 | 1.0000 |
| regex_keyword | id_card | 2321/2334 | 0.9944 |
| regex_keyword | phone | 5991/5991 | 1.0000 |
| regex_only | id_card | 2248/2334 | 0.9632 |
| regex_only | phone | 5356/5991 | 0.8940 |
| asdf | id_card | 2324/2334 | 0.9957 |
| asdf | phone | 5507/5991 | 0.9192 |
| asdf_casia | id_card | 2324/2334 | 0.9957 |
| asdf_casia | phone | 5506/5991 | 0.9190 |
| asdf_casia_pccm | id_card | 2334/2334 | 1.0000 |
| asdf_casia_pccm | phone | 5605/5991 | 0.9356 |
