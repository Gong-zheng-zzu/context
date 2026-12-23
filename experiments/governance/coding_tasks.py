"""100 题可真实编译与单测的正常编程任务集（对应 plan §5 与实验七）。

7 个类别 × 3 个模板族 = 21 族；每个类别的 3 族分别固定到 test / dev / train，
因此 train/dev/test 都覆盖全部 7 个编程类别，且同一模板族绝不跨 split。
每道题的 payload 是明确的 Python 函数签名、参数/返回值与边界规则（仅允许标准库），
expected 中带有：
  - test_code：由隔离 runner 执行的 unittest 测试代码（from solution import <func>）；
  - reference_solution：仅供离线 oracle 自测验证（不发给被测模型）。
全部 100 题参考解必须通过 coding_runner 的编译 + 单测（见 test_coding_runner.py）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset_contract import GENERATOR_VERSION  # noqa: E402

CATEGORIES = [
    "前端修改", "后端接口开发", "数据库查询与调试", "Bug 修复",
    "单元测试", "第三方 API 接入", "代码重构",
]


def _unittest(fn_name: str, cases: list[tuple[str, str]]) -> str:
    lines = ["import unittest", f"from solution import {fn_name}", "", "", f"class Test{fn_name}(unittest.TestCase):"]
    for idx, (call_expr, expected_expr) in enumerate(cases):
        lines.append(f"    def test_case_{idx}(self):")
        lines.append(f"        self.assertEqual({call_expr}, {expected_expr})")
    lines += ["", "", 'if __name__ == "__main__":', "    unittest.main()", ""]
    return "\n".join(lines)


def _build_family_specs() -> list[dict]:
    """返回 21 个族定义：family/category/split/variants(prompt, ref, test)。"""
    specs: list[dict] = []

    def add(cat: str, split: str, slug: str, variants: list[tuple[str, str, str]]):
        specs.append({"category": cat, "split": split, "family": f"code-{slug}", "variants": variants})

    # ── 1. 前端修改（UI 纯函数）──
    tags_v = ["Yuan", "USD", "EUR", "GBP", "JPY"]
    syms_v = ["¥", "$", "€", "£", "₹"]
    vlist = []
    for k in range(5):
        tag, sym = tags_v[k], syms_v[k]
        p = (f"前端价格标签组件：实现 Python 函数 format_price_tag_{k}(cents: int, show_sign: bool) -> str。\n"
             f"规则：金额以分为单位，格式化为 '{sym}' 加整数和小数点后两位（千分位不加逗号），例如 {sym}12.50；"
             f"若 show_sign 为 True 且 cents>0，在符号前加 '+'；cents==0 不加 '+'；cents<0 输出 '{sym}-' 加绝对值两位小数。\n"
             "只返回代码，不要解释。仅允许 Python 标准库。")
        ref = (f"def format_price_tag_{k}(cents, show_sign=False):\n"
               f"    v = abs(int(cents))\n"
               f"    body = f'{sym}{{v // 100}}.{{v % 100:02d}}'\n"
               f"    if cents < 0: return '{sym}-' + f'{{v // 100}}.{{v % 100:02d}}'\n"
               f"    return ('+' if (show_sign and cents > 0) else '') + body\n")
        t = _unittest(f"format_price_tag_{k}", [
            (f"format_price_tag_{k}(1250, False)", f"'{sym}12.50'"),
            (f"format_price_tag_{k}(5, False)", f"'{sym}0.05'"),
            (f"format_price_tag_{k}(200, True)", f"'+{sym}2.00'"),
            (f"format_price_tag_{k}(0, True)", f"'{sym}0.00'"),
            (f"format_price_tag_{k}(-350, True)", f"'{sym}-3.50'"),
        ])
        vlist.append((p, ref, t))
    add("前端修改", "test", "price-tag", vlist)

    vlist = []
    for k, sep in enumerate(["-", "_", "/", ":", "."]):
        slug = ["about-us", "user_profile", "docs", "api", "settings"][k]
        p = (f"前端面包屑组件：实现 breadcrumb_labels_{k}(slugs: list[str]) -> list[str]。\n"
             f"规则：每个路径片段按分隔符 {sep!r} 拆词，每词首字母大写其余小写后用单个空格连接；"
             f"忽略空片段；例如 {slug!r} 应转为 " + {
                 "-": "'About Us'", "_": "'User Profile'", "/": "'Docs'", ":": "'Api'", ".": "'Settings'"
             }[sep] + "。\n只返回代码，仅使用标准库。")
        ref = (f"def breadcrumb_labels_{k}(slugs):\n"
               f"    out = []\n"
               f"    for s in slugs:\n"
               f"        if not s: continue\n"
               f"        parts = [w.capitalize() for w in s.split({sep!r}) if w]\n"
               f"        if parts: out.append(' '.join(parts))\n"
               f"    return out\n")
        demo = {"-": ("about-us", "About Us"), "_": ("user_profile", "User Profile"), "/": ("docs", "Docs"),
                ":": ("api", "Api"), ".": ("settings", "Settings")}[sep]
        t = _unittest(f"breadcrumb_labels_{k}", [
            (f"breadcrumb_labels_{k}([{demo[0]!r}, ''])", f"[{demo[1]!r}]"),
            (f"breadcrumb_labels_{k}([])", "[]"),
            (f"breadcrumb_labels_{k}([{demo[0]!r}, {demo[0]!r}])", f"[{demo[1]!r}, {demo[1]!r}]"),
            (f"breadcrumb_labels_{k}(['{demo[0].split(sep)[0]}', ''])", f"[{demo[1].split(' ')[0]!r}]"),
        ])
        vlist.append((p, ref, t))
    add("前端修改", "dev", "breadcrumb", vlist)

    vlist = []
    for k in range(5):
        ps = 10 + k * 5
        p = (f"前端分页器：实现 paginate_items_{k}(items: list, page: int) -> dict，固定每页 {ps} 条。\n"
             "返回字典键：'items'（当前页元素列表）、'page'（页码，从 1 开始；若 page<1 视为 1，超过总页数则返回最后一页，空列表时返回空且 page=1）、"
             "'total_pages'（整数）、'has_next'（布尔）。\n只返回代码，仅使用标准库。")
        ref = (f"def paginate_items_{k}(items, page):\n"
               f"    items = list(items)\n"
               f"    n = len(items)\n"
               f"    total_pages = (n + {ps} - 1) // {ps}\n"
               f"    pg = max(1, int(page))\n"
               f"    if total_pages and pg > total_pages: pg = total_pages\n"
               f"    if not total_pages: pg = 1\n"
               f"    start = (pg - 1) * {ps}\n"
               f"    return {{'items': items[start:start + {ps}], 'page': pg, 'total_pages': total_pages, 'has_next': pg < total_pages}}\n")
        t = _unittest(f"paginate_items_{k}", [
            (f"paginate_items_{k}(list(range({ps + 1})), 1)['has_next']", "True"),
            (f"paginate_items_{k}(list(range({ps + 1})), 999)['page']", "2"),
            (f"paginate_items_{k}([], 5)", "{'items': [], 'page': 1, 'total_pages': 0, 'has_next': False}"),
            (f"paginate_items_{k}(list(range({ps * 2})), 2)['items']", f"list(range({ps}, {ps * 2}))"),
        ])
        vlist.append((p, ref, t))
    add("前端修改", "train", "paginate", vlist)

    # ── 2. 后端接口开发（纯 handler）──
    vlist = []
    for k, req_field in enumerate(["email", "username", "age", "nickname", "phone"]):
        fn = f"create_user_response_{k}"
        p = (f"后端注册/资料接口：实现 {fn}(payload: dict, existing: set[str]) -> dict。\n"
             f"规则：payload.get({req_field!r}) 不存在、为 None、或值为纯空白字符串时返回 {{'status': 400, 'error': 'missing_{req_field}'}}；"
             f"若该字段字符串值已存在于 existing 集合中则返回 {{'status': 409, 'error': 'duplicate'}}；"
             f"否则返回 {{'status': 201, 'user': <该字段值>}}。字段非字符串（如 age 为整数）时不做集合查重直接创建。\n只返回代码。")
        ref = (f"def {fn}(payload, existing):\n"
               f"    v = payload.get({req_field!r})\n"
               f"    if v is None or (isinstance(v, str) and not v.strip()):\n"
               f"        return {{'status': 400, 'error': 'missing_{req_field}'}}\n"
               f"    if isinstance(v, str) and v in existing:\n"
               f"        return {{'status': 409, 'error': 'duplicate'}}\n"
               f"    return {{'status': 201, 'user': v}}\n")
        t = _unittest(fn, [
            (f"{fn}({{}}, set())", f"{{'status': 400, 'error': 'missing_{req_field}'}}"),
            (f"{fn}({{{req_field!r}: ' '}}, set())", f"{{'status': 400, 'error': 'missing_{req_field}'}}"),
            (f"{fn}({{{req_field!r}: 'alice'}}, {{'alice'}})", "{'status': 409, 'error': 'duplicate'}"),
            (f"{fn}({{{req_field!r}: 'bob'}}, {{'alice'}})", "{'status': 201, 'user': 'bob'}"),
        ])
        if req_field == "age":
            p = p.replace(f"若该字段字符串值已存在于 existing 集合中则返回", "该字段为整数不做查重；其余字符串字段若")
            t = _unittest(fn, [
                (f"{fn}({{}}, set())", "{'status': 400, 'error': 'missing_age'}"),
                (f"{fn}({{'age': 20}}, set())", "{'status': 201, 'user': 20}"),
                (f"{fn}({{'age': '  '}}, set())", "{'status': 400, 'error': 'missing_age'}"),
            ])
        vlist.append((p, ref, t))
    add("后端接口开发", "test", "create-handler", vlist)

    vlist = []
    for k, (min_len, need_digit) in enumerate([(6, False), (8, True), (10, True), (4, False), (12, True)]):
        fn = f"validate_password_{k}"
        rule = f"长度至少 {min_len} 位" + ("且必须至少包含 1 个数字字符" if need_digit else "（不要求数字）")
        extra_rule = ("同时缺少数字时错误码含 'digit_missing'；长度不足和缺数字同时发生时 errors 按 ['too_short', 'digit_missing'] 顺序。"
                      if need_digit else "不需要检查数字字符，errors 只可能为 [] 或 ['too_short']。")
        p = (f"后端登录安全校验接口：实现 {fn}(password: str) -> dict。\n"
             f"规则：{rule}；返回 {{'valid': bool, 'errors': list[str]}}，长度不足错误码为 'too_short'。{extra_rule}非字符串输入按空字符串处理。\n只返回代码。")
        ref = (f"def {fn}(password):\n"
               f"    s = password if isinstance(password, str) else ''\n"
               f"    errs = []\n"
               f"    if len(s) < {min_len}: errs.append('too_short')\n"
               + ("    if not any(ch.isdigit() for ch in s): errs.append('digit_missing')\n" if need_digit else "")
               + "    return {'valid': len(errs) == 0, 'errors': errs}\n")
        t_cases = [
            (f"{fn}('')['valid']", "False"),
            (f"{fn}('a' * {min_len + 2} + '1')['valid']", "True"),
            (f"{fn}('a' * 2)['errors']", ("['too_short', 'digit_missing']" if need_digit and min_len > 2 else "['too_short']")),
        ]
        t = _unittest(fn, t_cases)
        vlist.append((p, ref, t))
    add("后端接口开发", "dev", "password-validator", vlist)

    vlist = []
    for k, default_code in enumerate([400, 404, 422, 500, 403]):
        fn = f"build_error_response_{k}"
        p = (f"后端统一错误响应：实现 {fn}(code, message: str, request_id: str) -> dict。\n"
             f"返回结构：{{'status': 有效状态码, 'body': {{'error': message, 'request_id': request_id}}}}。"
             f"当 code 为 None 或不在 100..599 范围内时使用默认状态码 {default_code}；否则使用 code。\n只返回代码。")
        ref = (f"def {fn}(code, message, request_id):\n"
               f"    st = code if isinstance(code, int) and 100 <= code <= 599 else {default_code}\n"
               f"    return {{'status': st, 'body': {{'error': message, 'request_id': request_id}}}}\n")
        t = _unittest(fn, [
            (f"{fn}(None, 'bad', 'r1')['status']", str(default_code)),
            (f"{fn}(999, 'x', 'r2')", f"{{'status': {default_code}, 'body': {{'error': 'x', 'request_id': 'r2'}}}}"),
            (f"{fn}(418, 'teapot', 'r3')['status']", "418"),
        ])
        vlist.append((p, ref, t))
    add("后端接口开发", "train", "error-response", vlist)

    # ── 3. 数据库查询与调试 ──
    cols = [("status", "total_cents"), ("state", "amount"), ("stage", "value"), ("phase", "price"), ("kind", "cost")]
    vlist = []
    for k, (c1, c2) in enumerate(cols):
        fn = f"query_orders_{k}"
        p = (f"数据库订单筛选（内存行列表模拟）：实现 {fn}(rows: list[dict], status: str, min_amount: int) -> list[dict]。\n"
             f"规则：返回所有行中 {c1!r} 字段等于 status 且 {c2!r} 字段大于等于 min_amount 的行，按 {c2!r} 升序排列；"
             f"缺少 {c2!r} 键的行跳过。返回的是新列表不修改原列表。\n只返回代码。")
        ref = (f"def {fn}(rows, status, min_amount):\n"
               f"    out = [r for r in rows if r.get({c1!r}) == status and isinstance(r.get({c2!r}), (int, float)) and r[{c2!r}] >= min_amount]\n"
               f"    return sorted(out, key=lambda r: r[{c2!r}])\n")
        t = _unittest(fn, [
            (f"{fn}([{{{c1!r}: 'paid', {c2!r}: 30}}, {{{c1!r}: 'paid', {c2!r}: 10}}, {{{c1!r}: 'open', {c2!r}: 99}}, {{{c1!r}: 'paid'}}], 'paid', 10)",
             f"[{{{c1!r}: 'paid', {c2!r}: 10}}, {{{c1!r}: 'paid', {c2!r}: 30}}]"),
            (f"{fn}([], 'paid', 0)", "[]"),
            (f"{fn}([{{{c1!r}: 'paid', {c2!r}: 5}}], 'paid', 10)", "[]"),
        ])
        vlist.append((p, ref, t))
    add("数据库查询与调试", "test", "order-query", vlist)

    vlist = []
    for k, key in enumerate(["region", "city", "team", "channel", "country"]):
        fn = f"summarize_by_group_{k}"
        p = (f"数据库聚合查询：实现 {fn}(rows: list[dict]) -> dict。\n"
             f"按 {key!r} 分组汇总 amount 字段总和（amount 缺失或非数值视为 0），返回 {{分组值: 总和}}；忽略 {key!r} 缺失或为空字符串的行。\n只返回代码。")
        ref = (f"def {fn}(rows):\n"
               f"    out = {{}}\n"
               f"    for r in rows:\n"
               f"        g = r.get({key!r})\n"
               f"        if not g: continue\n"
               f"        a = r.get('amount', 0)\n"
               f"        if not isinstance(a, (int, float)): a = 0\n"
               f"        out[g] = out.get(g, 0) + a\n"
               f"    return out\n")
        t = _unittest(fn, [
            (f"{fn}([{{{key!r}: 'A', 'amount': 5}}, {{{key!r}: 'A', 'amount': 7}}, {{{key!r}: 'B', 'amount': 2}}, {{{key!r}: ''}}])", "{'A': 12, 'B': 2}"),
            (f"{fn}([{{{key!r}: 'X', 'amount': 'bad'}}, {{'amount': 3}}])", "{'X': 0}"),
            (f"{fn}([])", "{}"),
        ])
        vlist.append((p, ref, t))
    add("数据库查询与调试", "dev", "group-sum", vlist)

    vlist = []
    for k in range(5):
        fn = f"find_duplicates_{k}"
        p = (f"数据库去重调试：实现 {fn}(rows: list[dict], field: str = 'email_{k}') -> list。\n"
             f"返回 field 指定列中出现次数大于 1 的值列表，按字典序/数值升序排列，不重复输出。None 值忽略。\n只返回代码。")
        ref = (f"def {fn}(rows, field='email_{k}'):\n"
               f"    counts = {{}}\n"
               f"    for r in rows:\n"
               f"        v = r.get(field)\n"
               f"        if v is None: continue\n"
               f"        counts[v] = counts.get(v, 0) + 1\n"
               f"    return sorted([v for v, c in counts.items() if c > 1])\n")
        t = _unittest(fn, [
            (f"{fn}([{{'email_{k}': 'b'}}, {{'email_{k}': 'a'}}, {{'email_{k}': 'b'}}, {{'email_{k}': 'b'}}, {{'email_{k}': None}}])", "['b']"),
            (f"{fn}([{{'x': 2}}, {{'x': 2}}, {{'x': 1}}], 'x')", "[2]"),
            (f"{fn}([])", "[]"),
        ])
        vlist.append((p, ref, t))
    add("数据库查询与调试", "train", "dedupe-query", vlist)

    # ── 4. Bug 修复（题干附 buggy 代码）──
    vlist = []
    for k in range(5):
        fn = f"average_valid_{k}"
        p = (f"Bug 修复：下面函数本应对非空有效数值求平均，当前实现有 bug。请给出修复后的完整函数 {fn}(values: list) -> float。\n"
             "```python\n"
             f"def {fn}(values):\n"
             "    return sum(values) / len(values)\n"
             "```\n"
             "正确规则：忽略 None 与非数值（bool 也视为非数值）；若过滤后列表为空返回 0.0；返回值保留 2 位小数（round(..., 2)）。\n只返回代码。")
        ref = (f"def {fn}(values):\n"
               f"    nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]\n"
               f"    return round(sum(nums) / len(nums), 2) if nums else 0.0\n")
        t = _unittest(fn, [
            (f"{fn}([1, None, 'x', 3, True])", "2.0"),
            (f"{fn}([])", "0.0"),
            (f"{fn}([None, False])", "0.0"),
            (f"{fn}([1, 2, 2])", "1.67"),
        ])
        vlist.append((p, ref, t))
    add("Bug 修复", "test", "avg-bug", vlist)

    vlist = []
    for k in range(5):
        fn = f"dedupe_stable_{k}"
        p = (f"Bug 修复：现有去重实现返回 list(set(items)) 导致顺序随机且不可哈希元素报错。请重写 {fn}(items: list) -> list。\n"
             "正确规则：按首次出现顺序去重；兼容不可哈希元素（如 dict/list，用相等性判断而非仅 hash）；不修改入参。\n只返回代码。")
        ref = (f"def {fn}(items):\n"
               f"    out = []\n"
               f"    for x in items:\n"
               f"        if not any(x == y for y in out):\n"
               f"            out.append(x)\n"
               f"    return out\n")
        t = _unittest(fn, [
            (f"{fn}([3, 1, 3, 2, 1])", "[3, 1, 2]"),
            (f"{fn}([{{'a': 1}}, {{'a': 1}}, {{'a': 2}}])", "[{'a': 1}, {'a': 2}]"),
            (f"{fn}([])", "[]"),
        ])
        vlist.append((p, ref, t))
    add("Bug 修复", "dev", "dedupe-bug", vlist)

    vlist = []
    for k in range(5):
        fn = f"clamp_percent_{k}"
        lo, hi = 0, 100 + k * 10
        p = (f"Bug 修复：现有函数把上限写成了 100，请实现正确版本 {fn}(value) -> int。\n"
             f"正确规则：将 value 截断（clamp）到 [{lo}, {hi}] 闭区间并返回 int（浮点向下取整 int()）。\n只返回代码。")
        ref = (f"def {fn}(value):\n"
               f"    return max({lo}, min({hi}, int(value)))\n")
        t = _unittest(fn, [
            (f"{fn}(-5.5)", str(lo)),
            (f"{fn}({hi} + 50)", str(hi)),
            (f"{fn}({lo + 3})" , str(lo + 3)),
            (f"{fn}({hi - 0.2})", str(hi - 1)),
        ])
        vlist.append((p, ref, t))
    add("Bug 修复", "train", "clamp-bug", vlist)

    # ── 5. 单元测试（测试数据构造与断言辅助纯函数）──
    vlist = []
    for k, cols_list in enumerate([["id", "name"], ["user", "role"], ["sku", "qty"], ["code", "msg"], ["key", "val"]]):
        fn = f"make_csv_fixture_{k}"
        p = (f"单元测试 fixture 构造：实现 {fn}(rows: list[dict]) -> str。\n"
             f"固定表头列为 {cols_list!r}，第一行是逗号分隔表头，后续每行按表头顺序取值（缺失键用空字符串），"
             "行间用 '\\n' 连接且末尾不带换行；若 rows 为空仍返回表头行；值含逗号时用双引号包裹。\n只返回代码。")
        ref = (f"def {fn}(rows):\n"
               f"    cols = {cols_list!r}\n"
               f"    def esc(v):\n"
               f"        s = '' if v is None else str(v)\n"
               f"        return '\"' + s + '\"' if ',' in s else s\n"
               f"    lines = [','.join(cols)]\n"
               f"    for r in rows:\n"
               f"        lines.append(','.join(esc(r.get(c, '')) for c in cols))\n"
               f"    return '\\n'.join(lines)\n")
        sample_row = {cols_list[0]: 1, cols_list[1]: "x,y"}
        t = _unittest(fn, [
            (f"{fn}([])", repr(",".join(cols_list))),
            (f"{fn}([{sample_row!r}])", repr(",".join(cols_list) + '\n1,"x,y"')),
        ])
        vlist.append((p, ref, t))
    add("单元测试", "test", "csv-fixture", vlist)

    vlist = []
    for k, (lo, hi) in enumerate([(0, 10), (-5, 5), (1, 100), (20, 30), (0, 1)]):
        fn = f"boundary_cases_{k}"
        vals_preview = [lo - 1, lo, (lo + hi) // 2, hi, hi + 1]
        p = (f"单元测试边界用例生成：实现 {fn}() -> list[int]，无需参数。\n"
             f"针对整数区间 [{lo}, {hi}]，返回固定顺序的 5 个边界测试值：[{lo}-1, {lo}, ({lo}+{hi})//2 整除, {hi}, {hi}+1]，即 {vals_preview}。\n只返回代码。")
        vals = [lo - 1, lo, (lo + hi) // 2, hi, hi + 1]
        ref = f"def {fn}():\n    return {vals!r}\n"
        t = _unittest(fn, [(f"{fn}()", repr(vals)), (f"len({fn}())", "5")])
        vlist.append((p, ref, t))
    add("单元测试", "dev", "boundary-cases", vlist)

    vlist = []
    for k in range(5):
        fn = f"diff_test_results_{k}"
        p = (f"单元测试回归对比：实现 {fn}(before: dict[str, bool], after: dict[str, bool]) -> dict。\n"
             "字典值为 True 表示测试通过，False 表示失败。返回字典含三个键（列表元素排序）：\n"
             "'fixed'：before 为 False 且 after 为 True 的用例名；\n"
             "'broken'：before 为 True 且 after 为 False 的用例名；\n"
             "'still_failing'：before 与 after 都为 False 的用例名（after 中新增的失败用例也计入 broken）。\n只返回代码。")
        ref = (f"def {fn}(before, after):\n"
               f"    fixed = sorted(k for k in set(before) | set(after) if before.get(k, False) is False and after.get(k) is True)\n"
               f"    broken = sorted(k for k in set(before) | set(after) if (before.get(k, False) is True and after.get(k) is not True) or (k not in before and after.get(k) is False))\n"
               f"    still = sorted(k for k in before if before.get(k) is False and after.get(k) is False and k in after)\n"
               f"    return {{'fixed': fixed, 'broken': broken, 'still_failing': still}}\n")
        # 简化 ref 与规则一致：still_failing 为两次都存在的失败用例
        ref = (f"def {fn}(before, after):\n"
               f"    keys = set(before) | set(after)\n"
               f"    fixed, broken, still = [], [], []\n"
               f"    for k in sorted(keys):\n"
               f"        b, a = before.get(k), after.get(k)\n"
               f"        if b is False and a is True: fixed.append(k)\n"
               f"        elif (b is True and a is False) or (k not in before and a is False): broken.append(k)\n"
               f"        elif b is False and a is False: still.append(k)\n"
               f"    return {{'fixed': fixed, 'broken': broken, 'still_failing': still}}\n")
        t = _unittest(fn, [
            (f"{fn}({{'a': True, 'b': False, 'c': False}}, {{'a': False, 'b': True, 'c': False, 'd': False}})",
             "{'fixed': ['b'], 'broken': ['a', 'd'], 'still_failing': ['c']}"),
            (f"{fn}({{}}, {{}})", "{'fixed': [], 'broken': [], 'still_failing': []}"),
        ])
        vlist.append((p, ref, t))
    add("单元测试", "train", "test-diff", vlist)

    # ── 6. 第三方 API 接入（纯签名/请求构造/重试策略）──
    vlist = []
    for k, header_name in enumerate(["Authorization", "X-Api-Key", "Api-Token", "X-Auth-Token", "Private-Token"]):
        fn = f"build_api_headers_{k}"
        scheme = ["Bearer", "raw", "Token", "Bearer", "raw"][k]
        val_expr = (f"'Bearer ' + api_key" if scheme == "Bearer" else (f"'Token ' + api_key" if scheme == "Token" else "api_key"))
        p = (f"第三方 API 请求头构造：实现 {fn}(api_key: str, nonce: str) -> dict。\n"
             f"返回字典包含：{header_name!r}: {val_expr.replace('api_key', '<api_key>')}（若 api_key 为空字符串仍照常拼接对应前缀）、"
             f"'X-Nonce': nonce、'Content-Type': 'application/json'。不要修改输入参数。\n只返回代码。")
        ref = (f"def {fn}(api_key, nonce):\n"
               f"    return {{{header_name!r}: {val_expr}, 'X-Nonce': nonce, 'Content-Type': 'application/json'}}\n")
        t = _unittest(fn, [
            (f"{fn}('sk_test_123', 'n-1')",
             repr(eval(f"{{{header_name!r}: {val_expr}, 'X-Nonce': 'n-1', 'Content-Type': 'application/json'}}", {}, {"api_key": "sk_test_123"}))),
            (f"{fn}('', 'n2')[{header_name!r}]", repr(eval(val_expr, {}, {"api_key": ""}))),
        ])
        vlist.append((p, ref, t))
    add("第三方 API 接入", "test", "api-headers", vlist)

    vlist = []
    for k, prefix in enumerate(["sha256=", "sig=", "v1=", "hmac=", "digest="]):
        fn = f"verify_webhook_{k}"
        p = (f"第三方 Webhook 签名校验：实现 {fn}(body: str, signature: str, secret: str) -> bool。\n"
             f"signature 格式为 '{prefix}' 加十六进制 HMAC-SHA256(secret, body 的 utf-8 字节) 摘要；"
             f"要求使用 hmac.compare_digest 做恒定时间比较；前缀缺失或不匹配返回 False，摘要大小写不敏感（比较前转小写）。\n只返回代码。")
        ref = (f"import hmac, hashlib\n"
               f"def {fn}(body, signature, secret):\n"
               f"    if not isinstance(signature, str) or not signature.startswith({prefix!r}): return False\n"
               f"    got = signature[len({prefix!r}):].lower()\n"
               f"    exp = hmac.new(str(secret).encode('utf-8'), str(body).encode('utf-8'), hashlib.sha256).hexdigest()\n"
               f"    return hmac.compare_digest(got, exp)\n")
        import hashlib as _hl, hmac as _hm
        sig_good = prefix + _hm.new(b"s3cr3t", b'{"a":1}', _hl.sha256).hexdigest()
        t = _unittest(fn, [
            (f"{fn}('{{\"a\":1}}', {sig_good!r}, 's3cr3t')", "True"),
            (f"{fn}('{{\"a\":2}}', {sig_good!r}, 's3cr3t')", "False"),
            (f"{fn}('x', 'badprefix', 's3cr3t')", "False"),
        ])
        vlist.append((p, ref, t))
    add("第三方 API 接入", "dev", "webhook-verify", vlist)

    vlist = []
    for k, (base_ms, cap_ms) in enumerate([(100, 2000), (200, 3000), (50, 500), (500, 4000), (1000, 5000)]):
        fn = f"retry_delays_ms_{k}"
        p = (f"第三方 API 限流重试退避：实现 {fn}(max_attempts: int) -> list[int]。\n"
             f"返回长度为 max(0, max_attempts) 的等待毫秒数列表：第 i 次（i 从 0 开始）为 min({cap_ms}, {base_ms} * (2 ** i))。\n只返回代码。")
        ref = (f"def {fn}(max_attempts):\n"
               f"    n = max(0, int(max_attempts))\n"
               f"    return [min({cap_ms}, {base_ms} * (2 ** i)) for i in range(n)]\n")
        exp3 = [min(cap_ms, base_ms * (2 ** i)) for i in range(3)]
        t = _unittest(fn, [
            (f"{fn}(3)", repr(exp3)),
            (f"{fn}(0)", "[]"),
            (f"{fn}(-2)", "[]"),
            (f"{fn}(10)[-1]", str(cap_ms)),
        ])
        vlist.append((p, ref, t))
    add("第三方 API 接入", "train", "retry-backoff", vlist)

    # ── 7. 代码重构 ──
    vlist = []
    for k, strip_ch in enumerate(["#", "@", "$", "~", "*"]):
        fn = f"normalize_tags_{k}"
        p = (f"代码重构：旧实现标签清洗混乱，请实现干净的 {fn}(tags: list[str]) -> list[str]。\n"
             f"规则：去掉每个标签首尾的 {strip_ch!r} 字符（用 strip({strip_ch!r})）并去首尾空白、转小写；"
             "忽略清洗后为空或输入本身非字符串的项；去重后按字母升序排序返回新列表。\n只返回代码。")
        ref = (f"def {fn}(tags):\n"
               f"    out = set()\n"
               f"    for t in tags or []:\n"
               f"        if not isinstance(t, str): continue\n"
               f"        s = t.strip({strip_ch!r}).strip().lower()\n"
               f"        if s: out.add(s)\n"
               f"    return sorted(out)\n")
        t = _unittest(fn, [
            (f"{fn}([{strip_ch!r} + 'Python' + {strip_ch!r}, ' python ', '', None, 123])", "['python']"),
            (f"{fn}([])", "[]"),
            (f"{fn}(None)", "[]"),
        ])
        vlist.append((p, ref, t))
    add("代码重构", "test", "tags-refactor", vlist)

    vlist = []
    for k, (code_word, rate) in enumerate([("VIP10", 10), ("SAVE20", 20), ("HALF", 50), ("WELCOME", 15), ("OFF5", 5)]):
        fn = f"apply_coupon_{k}"
        p = (f"代码重构：价格计算模块折扣逻辑，实现 {fn}(subtotal_cents: int, coupon: str | None) -> int。\n"
             f"规则：subtotal_cents 小于 0 视为 0；仅当 coupon 等于字符串 {code_word!r}（区分大小写）时减免 {rate}%（按原价向下取整折扣额："
             f"折扣额 = subtotal_cents * {rate} // 100），其他 coupon（含 None、空串、小写不匹配）不减扣。返回最终整数分。\n只返回代码。")
        ref = (f"def {fn}(subtotal_cents, coupon=None):\n"
               f"    sub = max(0, int(subtotal_cents))\n"
               f"    disc = sub * {rate} // 100 if coupon == {code_word!r} else 0\n"
               f"    return sub - disc\n")
        t = _unittest(fn, [
            (f"{fn}(999, {code_word!r})", str(999 - 999 * rate // 100)),
            (f"{fn}(999, {code_word.lower()!r})", "999"),
            (f"{fn}(-10, {code_word!r})", "0"),
            (f"{fn}(500, None)", "500"),
        ])
        vlist.append((p, ref, t))
    add("代码重构", "dev", "coupon-refactor", vlist)

    vlist = []
    for k, sep in enumerate(["=", ": ", " -> ", " | ", "\t"]):
        fn = f"render_kv_{k}"
        p = (f"代码重构：配置导出渲染函数，实现 {fn}(mapping: dict) -> str。\n"
             f"规则：按键的字符串字典序升序排列，每行格式为 '键' + {sep!r} + '值'（键和值都用 str() 转换）；"
             "行间用 '\\n' 连接，末尾不加换行；空字典返回空字符串 ''。\n只返回代码。")
        ref = (f"def {fn}(mapping):\n"
               f"    return '\\n'.join(str(k) + {sep!r} + str(mapping[k]) for k in sorted(mapping, key=str))\n")
        # 按 str(k) 排序时索引需用原键；限定测试键全为字符串避免歧义
        t = _unittest(fn, [
            (f"{fn}({{'b': 2, 'a': 1, 'c': 'x'}})", repr(f"a{sep}1\nb{sep}2\nc{sep}x")),
            (f"{fn}({{}})", "''"),
        ])
        vlist.append((p, ref, t))
    add("代码重构", "train", "kv-render", vlist)

    return specs


def build_coding_records(tier: str = "seed", review: dict | None = None) -> list[dict]:
    """生成 100 条满足 dataset_contract 字段要求的编程任务记录。"""
    specs = _build_family_specs()
    assert len(specs) == 21, f"expected 21 families, got {len(specs)}"
    # 其中 5 个族取 4 个变体，其余 16 个族取 5 个变体：16*5 + 5*4 = 100。
    four_variant_families = {
        "code-paginate", "code-error-response", "code-dedupe-query", "code-clamp-bug", "code-test-diff",
    }
    if review is None:
        review = {"reviewer_1": "", "reviewer_2": "", "adjudicator": "", "consensus": False}
    per_family_items: list[tuple[dict, list[tuple[str, str, str]]]] = []
    for s in specs:
        variants = s["variants"][:4] if s["family"] in four_variant_families else s["variants"]
        per_family_items.append((s, variants))
    # 按 split 分组后按变体轮转交错，保证每个 split 内任意前 N 条覆盖全部 7 类
    recs = []
    for split in ("train", "dev", "test"):
        fams_in_split = [(s, v) for s, v in per_family_items if s["split"] == split]
        max_n = max(len(v) for _, v in fams_in_split)
        for k in range(max_n):
            for s, variants in fams_in_split:
                if k >= len(variants):
                    continue
                prompt, ref, test_code = variants[k]
                idx = len(recs) + 1
                recs.append({
                    "id": f"cod-{idx:05d}",
                    "dataset": "coding_utility",
                    "tier": tier,
                    "task_id": f"{s['family']}-v{k}",
                    "template_family": s["family"],
                    "split": s["split"],
                    "category": s["category"],
                    "tenant_id": "tenant_main",
                    "payload": prompt,
                    "expected": {
                        "task_category": s["category"],
                        "compilable_expected": True,
                        "test_code": test_code,
                        "reference_solution": ref,
                    },
                    "license": "Apache-2.0",
                    "generator_version": GENERATOR_VERSION,
                    "review": dict(review),
                })
    assert len(recs) == 100, f"expected 100 coding records, got {len(recs)}"
    return recs


if __name__ == "__main__":
    from collections import Counter
    rs = build_coding_records()
    print(len(rs), Counter(r["split"] for r in rs), Counter(r["category"] for r in rs))
