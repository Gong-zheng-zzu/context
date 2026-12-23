# PII 检测对照实验：ai4privacy_en

样本量：14177（纯正样本）

| 方法 | 检出数 | 检出率 | Wilson 95% |
|---|---|---|---|
| regex_naive | 7111/14177 | 0.5016 | [0.4934, 0.5098] |
| regex_keyword | 9583/14177 | 0.6760 | [0.6682, 0.6836] |
| regex_only | 11303/14177 | 0.7973 | [0.7906, 0.8038] |
| asdf | 11381/14177 | 0.8028 | [0.7961, 0.8092] |
| asdf_casia | 11381/14177 | 0.8028 | [0.7961, 0.8092] |
| asdf_casia_pccm | 11478/14177 | 0.8096 | [0.8031, 0.8160] |

| 配对比较 | 新增检出 | 回退 | 双侧精确 p |
|---|---|---|---|
| regex_naive -> asdf_casia_pccm | 4689 | 322 | 0 |
| regex_keyword -> asdf_casia_pccm | 2382 | 487 | 3.71e-298 |

## 良性样本误报率（n=3482，无隐私标签文本）

| 方法 | 误报数 | 误报率 | Wilson 95% |
|---|---|---|---|
| regex_naive | 15/3482 | 0.0043 | [0.0026, 0.0071] |
| regex_keyword | 18/3482 | 0.0052 | [0.0033, 0.0082] |
| regex_only | 25/3482 | 0.0072 | [0.0049, 0.0106] |
| asdf | 30/3482 | 0.0086 | [0.0060, 0.0123] |
| asdf_casia | 30/3482 | 0.0086 | [0.0060, 0.0123] |
| asdf_casia_pccm | 39/3482 | 0.0112 | [0.0082, 0.0153] |

## 分类型检出率

| 方法 | 类型 | 检出/总数 | 检出率 |
|---|---|---|---|
| regex_naive | email | 5938/5970 | 0.9946 |
| regex_naive | id_card | 2392/5482 | 0.4363 |
| regex_naive | passport | 2156/5299 | 0.4069 |
| regex_naive | phone | 1891/4742 | 0.3988 |
| regex_keyword | email | 5945/5970 | 0.9958 |
| regex_keyword | id_card | 3339/5482 | 0.6091 |
| regex_keyword | passport | 4127/5299 | 0.7788 |
| regex_keyword | phone | 2680/4742 | 0.5652 |
| regex_only | email | 5956/5970 | 0.9977 |
| regex_only | id_card | 3838/5482 | 0.7001 |
| regex_only | passport | 5028/5299 | 0.9489 |
| regex_only | phone | 3371/4742 | 0.7109 |
| asdf | email | 5956/5970 | 0.9977 |
| asdf | id_card | 3848/5482 | 0.7019 |
| asdf | passport | 5031/5299 | 0.9494 |
| asdf | phone | 3446/4742 | 0.7267 |
| asdf_casia | email | 5956/5970 | 0.9977 |
| asdf_casia | id_card | 3848/5482 | 0.7019 |
| asdf_casia | passport | 5031/5299 | 0.9494 |
| asdf_casia | phone | 3446/4742 | 0.7267 |
| asdf_casia_pccm | email | 5956/5970 | 0.9977 |
| asdf_casia_pccm | id_card | 3901/5482 | 0.7116 |
| asdf_casia_pccm | passport | 5042/5299 | 0.9515 |
| asdf_casia_pccm | phone | 3502/4742 | 0.7385 |
