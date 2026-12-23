# PII 检测对照实验：ai4privacy_en

样本量：14177（纯正样本）

| 方法 | 检出数 | 检出率 | Wilson 95% |
|---|---|---|---|
| regex_naive | 7111/14177 | 0.5016 | [0.4934, 0.5098] |
| regex_keyword | 9583/14177 | 0.6760 | [0.6682, 0.6836] |
| regex_only | 11299/14177 | 0.7970 | [0.7903, 0.8035] |
| asdf | 10913/14177 | 0.7698 | [0.7628, 0.7766] |
| asdf_casia | 10913/14177 | 0.7698 | [0.7628, 0.7766] |
| asdf_casia_pccm | 11139/14177 | 0.7857 | [0.7789, 0.7924] |

| 配对比较 | 新增检出 | 回退 | 双侧精确 p |
|---|---|---|---|
| regex_naive -> asdf_casia_pccm | 4393 | 365 | 0 |
| regex_keyword -> asdf_casia_pccm | 2142 | 586 | 7.57e-207 |

## 良性样本误报率（n=3482，无隐私标签文本）

| 方法 | 误报数 | 误报率 | Wilson 95% |
|---|---|---|---|
| regex_naive | 15/3482 | 0.0043 | [0.0026, 0.0071] |
| regex_keyword | 18/3482 | 0.0052 | [0.0033, 0.0082] |
| regex_only | 25/3482 | 0.0072 | [0.0049, 0.0106] |
| asdf | 29/3482 | 0.0083 | [0.0058, 0.0119] |
| asdf_casia | 29/3482 | 0.0083 | [0.0058, 0.0119] |
| asdf_casia_pccm | 68/3482 | 0.0195 | [0.0154, 0.0247] |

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
| regex_only | id_card | 3835/5482 | 0.6996 |
| regex_only | passport | 5027/5299 | 0.9487 |
| regex_only | phone | 3371/4742 | 0.7109 |
| asdf | email | 5953/5970 | 0.9972 |
| asdf | id_card | 3662/5482 | 0.6680 |
| asdf | passport | 4982/5299 | 0.9402 |
| asdf | phone | 3105/4742 | 0.6548 |
| asdf_casia | email | 5953/5970 | 0.9972 |
| asdf_casia | id_card | 3662/5482 | 0.6680 |
| asdf_casia | passport | 4982/5299 | 0.9402 |
| asdf_casia | phone | 3105/4742 | 0.6548 |
| asdf_casia_pccm | email | 5954/5970 | 0.9973 |
| asdf_casia_pccm | id_card | 3785/5482 | 0.6904 |
| asdf_casia_pccm | passport | 5003/5299 | 0.9441 |
| asdf_casia_pccm | phone | 3238/4742 | 0.6828 |
