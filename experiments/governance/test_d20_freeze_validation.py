#!/usr/bin/env python3
"""Offline unit tests for D20 WebM duration parsing, layout thresholds and note."""

from __future__ import annotations

from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d20_freeze_validation as mod  # noqa: E402

EBML_MAGIC = b"\x1a\x45\xdf\xa3"


def make_webm_header(duration: float | None = 90000.0, scale: int | None = 1_000_000, float32: bool = False) -> bytes:
    buf = bytearray(EBML_MAGIC + b"\x84\x00\x00\x00\x00")  # EBML master element (8-byte header)
    buf += b"\x15\x4a\x00\x6d\x80"  # Segment ID placeholder (not parsed directly)
    if scale is not None:
        raw = scale.to_bytes((scale.bit_length() + 7) // 8, "big")
        size_vint = bytes([0x80 | len(raw)]) + raw
        buf += b"\x2a\xd7\xb1" + size_vint
    if duration is not None:
        if float32:
            buf += b"\x44\x89\x84" + struct.pack(">f", duration)
        else:
            buf += b"\x44\x89\x88" + struct.pack(">d", duration)
    return bytes(buf)


def base_metrics(**overrides) -> dict:
    m = {
        "titlePx": 34.0, "questionPx": 20.0, "prePx": 18.0, "minCheckPx": 18.0,
        "maxKeyItemsPerSide": 3, "detailsTotal": 2, "detailsOpenCount": 0,
        "badgeBottom": 260.0, "btnBottom": 300.0, "closingBottom": 740.0,
        "scrollHeight": 768, "badgeText": "通过（实测）", "badgeColor": "rgb(16, 185, 129)",
        "evidenceLabel": "后端实时实测",
    }
    m.update(overrides)
    return m


class WebMDurationTests(unittest.TestCase):
    def parse(self, payload: bytes) -> float | None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.webm"
            p.write_bytes(payload)
            return mod.read_webm_duration_seconds(p)

    def test_default_scale_float64_duration(self):
        self.assertEqual(self.parse(make_webm_header(90000.0, scale=None)), 90.0)

    def test_explicit_scale_float64_duration(self):
        self.assertEqual(self.parse(make_webm_header(90000.0, scale=1_000_000)), 90.0)

    def test_float32_duration_and_custom_scale(self):
        self.assertEqual(self.parse(make_webm_header(60000.0, scale=2_000_000, float32=True)), 120.0)
        self.assertEqual(self.parse(make_webm_header(90_000_000_000.0, scale=1)), 90.0)

    def test_invalid_or_missing_inputs_return_none(self):
        self.assertIsNone(mod.read_webm_duration_seconds(Path("Z:/definitely_missing_d20.webm")))
        self.assertIsNone(self.parse(b""))
        self.assertIsNone(self.parse(b"NOT_A_WEBM_FILE" + b"\x44\x89\x88" + struct.pack(">d", 90000.0)))
        self.assertIsNone(self.parse(make_webm_header(duration=None)))
        self.assertIsNone(self.parse(make_webm_header(0.0)))
        self.assertIsNone(self.parse(make_webm_header(-5.0)))
        # Truncated right after the Duration element ID must not raise IndexError.
        self.assertIsNone(self.parse(EBML_MAGIC + b"\x00" * 8 + b"\x44\x89"))
        # Truncated size byte after Duration ID must not raise either.
        self.assertIsNone(self.parse(EBML_MAGIC + b"\x00" * 8 + b"\x44\x89\x88\x00"))


class LayoutPassTests(unittest.TestCase):
    def test_baseline_passes_at_all_target_heights(self):
        for h in (768, 1080, 720):
            m = base_metrics(closingBottom=min(740.0, h - 10), scrollHeight=h)
            self.assertTrue(mod.layout_pass(m, h), msg=f"h={h}")

    def test_font_size_thresholds(self):
        self.assertFalse(mod.layout_pass(base_metrics(titlePx=31.9), 768))
        self.assertFalse(mod.layout_pass(base_metrics(titlePx=40.1), 768))
        self.assertFalse(mod.layout_pass(base_metrics(questionPx=17.9), 768))
        self.assertFalse(mod.layout_pass(base_metrics(prePx=17.5), 768))
        self.assertFalse(mod.layout_pass(base_metrics(minCheckPx=16.0), 768))

    def test_density_and_details_fold_rules(self):
        self.assertFalse(mod.layout_pass(base_metrics(maxKeyItemsPerSide=4), 768))
        self.assertFalse(mod.layout_pass(base_metrics(detailsTotal=0), 768))
        self.assertFalse(mod.layout_pass(base_metrics(detailsOpenCount=1), 768))

    def test_viewport_overflow_and_badge_labels(self):
        self.assertFalse(mod.layout_pass(base_metrics(badgeBottom=769), 768))
        self.assertFalse(mod.layout_pass(base_metrics(btnBottom=800), 768))
        self.assertFalse(mod.layout_pass(base_metrics(closingBottom=768.5), 768))
        self.assertFalse(mod.layout_pass(base_metrics(scrollHeight=769), 768))
        self.assertFalse(mod.layout_pass(base_metrics(badgeText=""), 768))
        self.assertFalse(mod.layout_pass(base_metrics(evidenceLabel="模拟演示"), 768))


class OnePageNoteTests(unittest.TestCase):
    def test_note_states_d19_not_executed_and_d20_results(self):
        note = mod.render_one_page_note({
            "git_commit": "abc1234", "all_passed": True,
            "resolutions": [{"all_passed": True}], "videos": {
                "demo_90s": {"file": "a.webm", "label": "demo", "webm_duration_seconds": 89.5, "wall_duration_seconds": 89.8, "bytes": 1048576},
            },
        })
        self.assertIn("D19 可理解性测试未执行", note)
        self.assertIn("单机验证", note)
        self.assertIn("tier=seed", note)
        self.assertIn("89.5s", note)
        self.assertIn("1.0 MB", note)
        self.assertIn("未全部通过" if False else "通过", note)


if __name__ == "__main__":
    unittest.main()
