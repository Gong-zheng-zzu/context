# -*- coding: utf-8 -*-
"""多模态脱敏的两条基线，用于给「对比」二字提供对照。

不依赖服务端：基线是图像处理的固定策略，可在同一批语料上本地计算。
指标与 multimodal_eval.py 完全一致（真值区域内被改动像素比例、真值区外不变比例）。
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from multimodal_eval import H, W, _scene, _gradient_energy  # noqa: E402

OUT = Path(r"d:\context\context-keeper-main\experiments\results\multimodal")

PLAN = [("qr", 12), ("card", 12), ("dense", 12), ("plain", 12), ("skin", 12)]
BLOCK = 36


def mosaic(image: np.ndarray, block: int = BLOCK) -> np.ndarray:
    """与视侧实现一致的块均值马赛克。"""
    height, width = image.shape[:2]
    out = image.copy()
    for top in range(0, height, block):
        for left in range(0, width, block):
            patch = image[top:min(top + block, height), left:min(left + block, width)]
            out[top:top + patch.shape[0], left:left + patch.shape[1]] = patch.reshape(-1, 3).mean(axis=0).astype(np.uint8)
    return out


def center_roi(image: np.ndarray) -> np.ndarray:
    """固定中心框打码：不看内容，位置写死。"""
    out = image.copy()
    size = 240
    top = (image.shape[0] - size) // 2
    left = (image.shape[1] - size) // 2
    out[top:top + size, left:left + size] = mosaic(image[top:top + size, left:left + size])
    return out


POLICIES = {
    "B1 不处理": lambda array: array,
    "B2 固定中心框打码": center_roi,
    "B3 全图打码": lambda array: mosaic(array),
}


def run() -> dict:
    kind_order = {name: index for index, (name, _) in enumerate(PLAN)}
    results = {name: [] for name in POLICIES}
    for kind, count in PLAN:
        for index in range(count):
            seed = 20260000 + kind_order[kind] * 100 + index
            png, gt = _scene(kind, seed=seed)
            original = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.int16)
            for name, policy in POLICIES.items():
                processed = policy(original.astype(np.uint8)).astype(np.int16)
                diff = np.abs(processed - original).max(axis=2)
                record = {"kind": kind}
                if gt is not None:
                    x0, y0, x1, y1 = gt
                    record["coverage"] = float((diff[y0:y1, x0:x1] > 2).mean())
                    outside = np.ones((H, W), bool)
                    outside[y0:y1, x0:x1] = False
                    record["preservation"] = float((diff[outside] <= 2).mean())
                    gray_before = original[y0:y1, x0:x1].mean(axis=2)
                    gray_after = processed[y0:y1, x0:x1].mean(axis=2)
                    base = _gradient_energy(gray_before)
                    record["residual"] = float(_gradient_energy(gray_after) / base) if base > 0 else None
                else:
                    record["false_mask"] = bool((diff > 2).any())
                    record["preservation"] = float((diff <= 2).mean())
                results[name].append(record)

    summary = {}
    for name, records in results.items():
        positives = [r for r in records if r["kind"] in ("qr", "card", "dense")]
        negatives = [r for r in records if r["kind"] in ("plain", "skin")]
        summary[name] = {
            "coverage": float(np.mean([r["coverage"] for r in positives])),
            "leak": float(1 - np.mean([r["coverage"] for r in positives])),
            "residual": float(np.mean([r["residual"] for r in positives if r["residual"] is not None])),
            "false_mask": float(np.mean([1.0 if r.get("false_mask") else 0.0 for r in negatives])),
            "preservation": float(np.mean([r["preservation"] for r in records])),
        }
    return {"block_size": BLOCK, "summary": summary}


if __name__ == "__main__":
    data = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "multimodal_baselines.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("%-22s %-9s %-9s %-10s %-9s %-9s" % ("方案", "敏感区覆盖", "泄漏", "结构残留", "误掩", "非敏感保持"))
    for name, block in data["summary"].items():
        print("%-22s %-9.1f%% %-9.1f%% %-10.1f%% %-9.1f%% %-9.1f%%" % (
            name, block["coverage"] * 100, block["leak"] * 100, block["residual"] * 100,
            block["false_mask"] * 100, block["preservation"] * 100))
