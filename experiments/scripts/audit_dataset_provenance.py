# -*- coding: utf-8 -*-
"""盘点本地语料的来源线索：许可文件、manifest 声明、下载/生成脚本中的 URL。

只读，不修改任何文件。输出用于「数据来源可追溯」章节。
"""

import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path("experiments/datasets")
LICENSE_NAMES = {"license", "license.md", "license.txt", "notice", "notice.md", "readme", "readme.md"}
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


def scan_license_files():
    print("== 许可/说明文件 ==")
    found = 0
    for path in ROOT.rglob("*"):
        if path.is_file() and path.name.lower() in LICENSE_NAMES:
            found += 1
            text = path.read_text(encoding="utf-8", errors="ignore")
            head = " ".join(text.split())[:220]
            print("  %s\n    %s" % (path, head))
    if not found:
        print("  （无）")


def scan_manifests():
    print("\n== manifest 中的来源声明 ==")
    for path in ROOT.rglob("*manifest*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print("  %s 解析失败 %s" % (path, exc))
            continue
        keys = [k for k in data.keys()] if isinstance(data, dict) else []
        interesting = {k: data[k] for k in keys if re.search(r"source|url|licen|origin|cite|generat|method|note", k, re.I)}
        print("  %s" % path)
        if interesting:
            print("    %s" % json.dumps(interesting, ensure_ascii=False)[:300])
        else:
            print("    字段: %s" % ", ".join(keys[:10]))


def scan_scripts():
    print("\n== 脚本中的外部 URL ==")
    for path in sorted(Path("experiments/scripts").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        urls = sorted(set(URL_RE.findall(text)))
        urls = [u for u in urls if "127.0.0.1" not in u and "localhost" not in u]
        if urls:
            print("  %s" % path.name)
            for url in urls[:4]:
                print("    %s" % url)


def scan_ethics():
    print("\n== 伦理/协议相关表述 ==")
    hits = 0
    for path in list(ROOT.rglob("*.json"))[:400] + list(Path("experiments").glob("*.md")):
        if path.is_dir():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")[:4000]
        except Exception:
            continue
        for keyword in ("IRB", "伦理", "知情同意", "DUA", "数据使用协议"):
            if keyword in text:
                print("  %s 含「%s」" % (path, keyword))
                hits += 1
                break
    if not hits:
        print("  （无）")


scan_license_files()
scan_manifests()
scan_scripts()
scan_ethics()
