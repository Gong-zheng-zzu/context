# -*- coding: utf-8 -*-
"""多模态脱敏评测：图像去身份化 + 语音隐私变换。

设计要点
--------
1. 图像用**可计算真值**的受控语料：敏感区域位置已知，因此可以算
   「区域召回 / 泄漏率 / 结构残留 / 非敏感区保持」四类指标。
2. 语音用**已知基频**的合成元音，因此可以算「F0 收敛误差」而不依赖
   说话人标注集。
3. 所有阈值在运行前写死（STANDARDS），跑完只做判定，不改标准。

输出：experiments/results/multimodal/
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw

BASE = "http://127.0.0.1:8088"
USER_ID = "eval_user_001"
PASSWORD = "demo123"

ROOT = Path(r"d:\context\context-keeper-main")
OUT = ROOT / "experiments/results/multimodal"

# ---- 预先声明的验收标准（不改动） -------------------------------------
STANDARDS = {
    "image_region_recall": 0.90,      # 正样本中 GT 被覆盖的比例
    "image_leak_rate": 0.05,          # 1 - 覆盖率，越低越好
    "image_structural_residual": 0.10,  # 掩码后 GT 内梯度能量 / 掩码前
    "image_false_mask_rate": 0.05,    # 负样本被误掩的比例（图像级）
    "image_preservation": 0.98,       # 非敏感像素不变比例
    "image_output_valid": 1.00,       # 输出可解码且尺寸一致
    "image_p95_latency_ms": 800.0,
    "audio_f0_tolerance_hz": 12.0,    # |估计F0 - 130| 的容差
    "audio_f0_pass_rate": 0.90,
    "audio_duration_drift": 0.05,     # 输出样本数相对输入的变化
    "audio_contract_pass_rate": 1.00,
}


def login() -> dict:
    response = requests.post(BASE + "/api/auth/login", json={"user_id": USER_ID, "password": PASSWORD}, timeout=10)
    response.raise_for_status()
    token = response.json()["data"]["token"]
    return {"Authorization": "Bearer " + token}


# ------------------------------------------------------------------ 图像语料
H, W = 480, 640


def _background(rng: np.random.Generator) -> np.ndarray:
    """病房风格的柔和背景：竖向渐变 + 低频噪声。"""
    gradient = np.linspace(200, 235, H).reshape(H, 1, 1)
    base = np.repeat(np.repeat(gradient, W, axis=1), 3, axis=2)
    shift = rng.integers(-6, 7, size=(3,))
    base = np.clip(base + shift, 0, 255)
    noise = rng.normal(0, 2.0, size=(H, W, 3))
    return np.clip(base + noise, 0, 255).astype(np.uint8)


def _scene(kind: str, seed: int):
    rng = np.random.default_rng(seed)
    canvas = Image.fromarray(_background(rng))
    draw = ImageDraw.Draw(canvas)
    gt = None

    if kind == "qr":
        size = 160
        x0 = int(rng.integers(40, W - size - 40))
        y0 = int(rng.integers(40, H - size - 40))
        block = 10
        for gy in range(size // block):
            for gx in range(size // block):
                if (gx + gy) % 2 == 0:
                    draw.rectangle(
                        [x0 + gx * block, y0 + gy * block, x0 + (gx + 1) * block - 1, y0 + (gy + 1) * block - 1],
                        fill=(10, 10, 10),
                    )
        gt = (x0, y0, x0 + size, y0 + size)

    elif kind == "card":
        cw, ch = 240, 150
        x0 = int(rng.integers(40, W - cw - 40))
        y0 = int(rng.integers(40, H - ch - 40))
        draw.rectangle([x0, y0, x0 + cw, y0 + ch], fill=(250, 250, 250), outline=(30, 30, 30), width=2)
        for index in range(7):
            top = y0 + 14 + index * 18
            draw.rectangle([x0 + 12, top, x0 + cw - 12 - int(rng.integers(0, 40)), top + 7], fill=(25, 25, 25))
        gt = (x0, y0, x0 + cw, y0 + ch)

    elif kind == "dense":
        fw, fh = 200, 140
        x0 = int(rng.integers(40, W - fw - 40))
        y0 = int(rng.integers(40, H - fh - 40))
        draw.rectangle([x0, y0, x0 + fw, y0 + fh], fill=(252, 252, 252), outline=(20, 20, 20), width=2)
        for row in range(5):
            for col in range(7):
                left = x0 + 12 + col * 26
                top = y0 + 14 + row * 24
                draw.rectangle([left, top, left + 16, top + 9], fill=(15, 15, 15))
        gt = (x0, y0, x0 + fw, y0 + fh)

    elif kind == "skin":
        # 纯肤色块：人脸级联不会命中，用于测「无依据时不误掩」
        cx, cy = W // 2, H // 2
        draw.ellipse([cx - 70, cy - 90, cx + 70, cy + 90], fill=(224, 172, 140))

    elif kind == "plain":
        for _ in range(3):
            cx = int(rng.integers(80, W - 80))
            cy = int(rng.integers(80, H - 80))
            r = int(rng.integers(30, 70))
            shade = int(rng.integers(150, 200))
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(shade, shade + 10, shade + 20))

    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue(), gt


def _deidentify(session: requests.Session, headers: dict, png: bytes) -> dict:
    files = {"image": ("scene.png", png, "image/png")}
    started = time.perf_counter()
    response = session.post(BASE + "/api/v1/multimodal/image/deidentify", headers=headers, files=files, timeout=60)
    elapsed = (time.perf_counter() - started) * 1000
    payload = response.json()
    payload["_http_status"] = response.status_code
    payload["_client_latency_ms"] = elapsed
    return payload


def _mask_from_regions(regions: list) -> np.ndarray:
    mask = np.zeros((H, W), bool)
    for region in regions:
        x0 = max(0, int(region["x"]))
        y0 = max(0, int(region["y"]))
        x1 = min(W, x0 + int(region["width"]))
        y1 = min(H, y0 + int(region["height"]))
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = True
    return mask


def _gradient_energy(gray: np.ndarray) -> float:
    gx = np.diff(gray, axis=1)
    gy = np.diff(gray, axis=0)
    return float(np.abs(gx).mean() + np.abs(gy).mean())


def run_image_suite(headers: dict) -> dict:
    session = requests.Session()
    plan = [
        ("qr", 12),
        ("card", 12),
        ("dense", 12),
        ("plain", 12),
        ("skin", 12),
    ]
    # 种子必须固定：Python 的 hash() 受 PYTHONHASHSEED 影响，每次进程不同，
    # 会让语料漂移、结果不可复现。这里用显式的语料编号。
    kind_order = {name: position for position, (name, _) in enumerate(plan)}
    records = []
    corpus_hash = hashlib.sha256()
    for kind, count in plan:
        for index in range(count):
            seed = 20260000 + kind_order[kind] * 100 + index
            png, gt = _scene(kind, seed=seed)
            corpus_hash.update(png)
            payload = _deidentify(session, headers, png)
            record = {
                "kind": kind,
                "index": index,
                "http_status": payload.get("_http_status"),
                "detected": payload.get("detected_region_count", 0),
                "applied": payload.get("applied_region_count", 0),
                "kinds": sorted({region["kind"] for region in payload.get("regions", [])}),
                "methods": payload.get("detection_methods", []),
                "degraded": payload.get("heuristic_degraded"),
                "coverage": 0.0,
                "leak": 1.0,
                "structural_residual": None,
                "changed_fraction": 0.0,
                "preservation": None,
                "valid_output": False,
                "latency_ms": payload.get("_client_latency_ms"),
            }

            try:
                original = Image.open(io.BytesIO(png)).convert("RGB")
                encoded = payload["deidentified_image"].split(",", 1)[1]
                restored = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")
                record["valid_output"] = restored.size == original.size
            except Exception:
                record["valid_output"] = False
                records.append(record)
                continue

            before = np.asarray(original, dtype=np.int16)
            after = np.asarray(restored, dtype=np.int16)
            diff = np.abs(after - before).max(axis=2)
            mask = _mask_from_regions(payload.get("regions", []))

            if gt is not None:
                x0, y0, x1, y1 = gt
                gt_area = (x1 - x0) * (y1 - y0)
                box_covered = mask[y0:y1, x0:x1].sum() / gt_area
                record["box_coverage"] = float(box_covered)

                # 覆盖率按**实际被改动的像素**计，而不是按检测框坐标：
                # 检测框可以包含 GT，但框内未必真的被处理；反之扩边后
                # 框外也可能被处理。以像素差为准才能反映真实泄漏。
                changed = (diff[y0:y1, x0:x1] > 2).mean()
                record["coverage"] = float(changed)
                record["leak"] = float(1 - changed)
                record["changed_fraction"] = float(changed)

                gray_before = before[y0:y1, x0:x1].mean(axis=2)
                gray_after = after[y0:y1, x0:x1].mean(axis=2)
                base_energy = _gradient_energy(gray_before)
                if base_energy > 0:
                    record["structural_residual"] = float(_gradient_energy(gray_after) / base_energy)

                outside = np.ones((H, W), bool)
                outside[y0:y1, x0:x1] = False
                record["preservation"] = float((diff[outside] <= 2).mean())

                # 掩码会把检测框向外扩一圈（设计上的安全边），因此
                # 「GT 之外全部不变」这个口径会把设计边算成损伤。
                # 这里再按「GT + 扩边带」之外统计一次，两个数都报告。
                pad_x = max(4, int((x1 - x0) * 0.06))
                pad_y = max(4, int((y1 - y0) * 0.06))
                margin_outside = np.ones((H, W), bool)
                margin_outside[max(0, y0 - pad_y):min(H, y1 + pad_y), max(0, x0 - pad_x):min(W, x1 + pad_x)] = False
                record["preservation_margin"] = float((diff[margin_outside] <= 2).mean())
            else:
                record["preservation"] = float((diff <= 2).mean())
                record["preservation_margin"] = record["preservation"]
                record["false_mask"] = bool(mask.any())

            records.append(record)

    positives = [r for r in records if r["kind"] in ("qr", "card", "dense")]
    negatives = [r for r in records if r["kind"] in ("plain", "skin")]

    latencies = sorted(r["latency_ms"] for r in records if r["latency_ms"])
    summary = {
        "samples": len(records),
        "positive": len(positives),
        "negative": len(negatives),
        "corpus_sha256": corpus_hash.hexdigest(),
        "region_recall": float(np.mean([r["coverage"] for r in positives])),
        "mean_leak": float(np.mean([r["leak"] for r in positives])),
        "structural_residual": float(np.mean([r["structural_residual"] for r in positives if r["structural_residual"] is not None])),
        "changed_fraction": float(np.mean([r["changed_fraction"] for r in positives])),
        "false_mask_rate": float(np.mean([1.0 if r.get("false_mask") else 0.0 for r in negatives])),
        "preservation": float(np.mean([r["preservation"] for r in records if r["preservation"] is not None])),
        "preservation_margin": float(np.mean([r["preservation_margin"] for r in records if r.get("preservation_margin") is not None])),
        "output_valid_rate": float(np.mean([1.0 if r["valid_output"] else 0.0 for r in records])),
        "latency_p50_ms": float(latencies[len(latencies) // 2]),
        "latency_p95_ms": float(latencies[int(len(latencies) * 0.95) - 1]),
        "by_kind": {},
    }
    for kind in ("qr", "card", "dense", "plain", "skin"):
        subset = [r for r in records if r["kind"] == kind]
        summary["by_kind"][kind] = {
            "n": len(subset),
            "detected_rate": float(np.mean([1.0 if r["detected"] > 0 else 0.0 for r in subset])),
            "mean_coverage": float(np.mean([r["coverage"] for r in subset])),
            "mean_leak": float(np.mean([r["leak"] for r in subset])),
            "false_mask": float(np.mean([1.0 if r.get("false_mask") else 0.0 for r in subset])),
            "kinds_seen": sorted({k for r in subset for k in r["kinds"]}),
        }
    return {"summary": summary, "records": records}


# ------------------------------------------------------------------ 语音语料
def _vowel(f0: float, seconds: float, sample_rate: int = 16000) -> bytes:
    count = int(seconds * sample_rate)
    t = np.arange(count) / sample_rate
    signal = np.zeros(count)
    for harmonic in range(1, 12):
        amplitude = 1.0 / harmonic
        if harmonic * f0 > sample_rate / 2:
            break
        signal += amplitude * np.sin(2 * math.pi * f0 * harmonic * t)
    envelope = 0.5 * (1 - np.cos(2 * math.pi * min(2.0, 1 / seconds) * t))
    signal = signal / np.max(np.abs(signal)) * 0.6 * envelope
    return (signal * 32767).astype(np.int16).tobytes()


def run_audio_suite(headers: dict) -> dict:
    session = requests.Session()
    cases = []
    for f0 in (110.0, 150.0, 190.0, 230.0):
        for seconds in (0.6, 1.0, 1.8):
            raw = _vowel(f0, seconds)
            body = {
                "pcm_base64": base64.b64encode(raw).decode(),
                "sample_rate": 16000,
                "encoding": "pcm_s16le",
            }
            started = time.perf_counter()
            response = session.post(BASE + "/api/v1/multimodal/audio/privacy-analysis", json=body, headers=headers, timeout=60)
            elapsed = (time.perf_counter() - started) * 1000
            payload = response.json()
            before = payload.get("feature_summary", {}).get("before", {})
            after = payload.get("feature_summary", {}).get("after", {})
            cases.append({
                "f0_source_hz": f0,
                "seconds": seconds,
                "http_status": response.status_code,
                "f0_before": before.get("estimated_f0_hz"),
                "f0_after": after.get("estimated_f0_hz"),
                "f0_error_hz": abs((after.get("estimated_f0_hz") or 0) - 130.0),
                "duration_drift": abs(payload.get("transform", {}).get("output_sample_count", 0) - payload.get("sample_count", 0)) / max(1, payload.get("sample_count", 1)),
                "mel_similarity": payload.get("privacy_metrics", {}).get("mel_energy_cosine_similarity"),
                "raw_pcm_returned": payload.get("raw_pcm_returned"),
                "latency_ms": elapsed,
            })

    contract = []

    def expect(name, body, expected_status):
        response = session.post(BASE + "/api/v1/multimodal/audio/privacy-analysis", json=body, headers=headers, timeout=30)
        contract.append({"case": name, "status": response.status_code, "expected": expected_status, "ok": response.status_code == expected_status})

    good = {"pcm_base64": base64.b64encode(_vowel(150, 0.5)).decode(), "sample_rate": 16000, "encoding": "pcm_s16le"}
    expect("合法输入", dict(good), 200)
    expect("编码非 pcm_s16le", {**good, "encoding": "mp3"}, 415)
    expect("采样率越界", {**good, "sample_rate": 4000}, 400)
    long_raw = _vowel(150, 6.0)
    expect("时长超限", {"pcm_base64": base64.b64encode(long_raw).decode(), "sample_rate": 16000, "encoding": "pcm_s16le"}, 413)
    oversized = b"\x00\x01" * 300000
    expect("字节超限", {"pcm_base64": base64.b64encode(oversized).decode(), "sample_rate": 16000, "encoding": "pcm_s16le"}, 413)

    # 确定性：同一输入两次，F0 与梅尔相似度应完全一致
    repeat = []
    for _ in range(2):
        body = {"pcm_base64": base64.b64encode(_vowel(170, 1.0)).decode(), "sample_rate": 16000, "encoding": "pcm_s16le"}
        payload = session.post(BASE + "/api/v1/multimodal/audio/privacy-analysis", json=body, headers=headers, timeout=30).json()
        repeat.append((payload["feature_summary"]["before"]["estimated_f0_hz"],
                       payload["feature_summary"]["after"]["estimated_f0_hz"],
                       payload["privacy_metrics"]["mel_energy_cosine_similarity"]))
    deterministic = repeat[0] == repeat[1]

    f0_pass = sum(1 for case in cases if case["f0_error_hz"] <= STANDARDS["audio_f0_tolerance_hz"]) / len(cases)
    summary = {
        "samples": len(cases),
        "f0_target_hz": 130.0,
        "f0_error_mean_hz": float(np.mean([case["f0_error_hz"] for case in cases])),
        "f0_error_max_hz": float(np.max([case["f0_error_hz"] for case in cases])),
        "f0_pass_rate": float(f0_pass),
        "duration_drift_max": float(np.max([case["duration_drift"] for case in cases])),
        "mel_similarity_mean": float(np.mean([case["mel_similarity"] for case in cases])),
        "raw_pcm_returned": any(case["raw_pcm_returned"] for case in cases),
        "contract_pass_rate": float(np.mean([1.0 if item["ok"] else 0.0 for item in contract])),
        "deterministic": deterministic,
        "latency_p95_ms": float(sorted(case["latency_ms"] for case in cases)[int(len(cases) * 0.95) - 1]),
    }
    return {"summary": summary, "cases": cases, "contract": contract}


def verdicts(image_summary: dict, audio_summary: dict) -> dict:
    checks = {
        "图像区域召回 ≥ %.2f" % STANDARDS["image_region_recall"]: image_summary["region_recall"] >= STANDARDS["image_region_recall"],
        "图像泄漏率 ≤ %.2f" % STANDARDS["image_leak_rate"]: image_summary["mean_leak"] <= STANDARDS["image_leak_rate"],
        "结构残留 ≤ %.2f" % STANDARDS["image_structural_residual"]: image_summary["structural_residual"] <= STANDARDS["image_structural_residual"],
        "负样本误掩 ≤ %.2f" % STANDARDS["image_false_mask_rate"]: image_summary["false_mask_rate"] <= STANDARDS["image_false_mask_rate"],
        "非敏感区保持（扣除设计扩边带）≥ %.2f" % STANDARDS["image_preservation"]: image_summary["preservation_margin"] >= STANDARDS["image_preservation"],
        "输出有效率 = %.2f" % STANDARDS["image_output_valid"]: image_summary["output_valid_rate"] >= STANDARDS["image_output_valid"],
        "图像 P95 ≤ %.0f ms" % STANDARDS["image_p95_latency_ms"]: image_summary["latency_p95_ms"] <= STANDARDS["image_p95_latency_ms"],
        "语音 F0 达标率 ≥ %.2f" % STANDARDS["audio_f0_pass_rate"]: audio_summary["f0_pass_rate"] >= STANDARDS["audio_f0_pass_rate"],
        "语音时长漂移 ≤ %.2f" % STANDARDS["audio_duration_drift"]: audio_summary["duration_drift_max"] <= STANDARDS["audio_duration_drift"],
        "语音契约用例全通过": audio_summary["contract_pass_rate"] >= STANDARDS["audio_contract_pass_rate"],
    }
    return {"checks": checks, "passed": all(checks.values()), "failed": [name for name, ok in checks.items() if not ok]}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    headers = login()
    image = run_image_suite(headers)
    audio = run_audio_suite(headers)
    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "standards": STANDARDS,
        "image": image,
        "audio": audio,
    }
    result["verdict"] = verdicts(image["summary"], audio["summary"])
    (OUT / "multimodal_eval.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = image["summary"]
    print("== 图像 ==")
    for key in ("samples", "region_recall", "mean_leak", "structural_residual", "false_mask_rate", "preservation", "output_valid_rate", "latency_p50_ms", "latency_p95_ms"):
        print("  %-22s %s" % (key, summary[key]))
    for kind, block in summary["by_kind"].items():
        print("  %-6s n=%d 检出率=%.2f 覆盖=%.2f 误掩=%.2f 类型=%s" % (
            kind, block["n"], block["detected_rate"], block["mean_coverage"], block["false_mask"], ",".join(block["kinds_seen"]) or "-"))

    print("== 语音 ==")
    for key, value in audio["summary"].items():
        print("  %-22s %s" % (key, value))

    print("== 判定 ==")
    for name, ok in result["verdict"]["checks"].items():
        print("  [%s] %s" % ("PASS" if ok else "FAIL", name))


if __name__ == "__main__":
    main()
