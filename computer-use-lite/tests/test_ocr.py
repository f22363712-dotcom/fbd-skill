"""Slice V2-1 tests: WinRT OCR gap clustering, CJK spacing collapse, danger tagging, and denied apps."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from cu import gate


def test_cjk_inter_character_spaces_are_collapsed():
    from cu.ocr import cluster_ocr_lines

    raw_lines = [
        {
            "words": [
                {"text": "提", "x": 10, "y": 10, "w": 20, "h": 24},
                {"text": "交", "x": 32, "y": 10, "w": 20, "h": 24},
                {"text": "申", "x": 54, "y": 10, "w": 20, "h": 24},
                {"text": "请", "x": 76, "y": 10, "w": 20, "h": 24},
            ]
        },
        {
            "words": [
                {"text": "发", "x": 10, "y": 50, "w": 20, "h": 24},
                {"text": "送", "x": 32, "y": 50, "w": 20, "h": 24},
                {"text": "Submit", "x": 62, "y": 50, "w": 75, "h": 24},
            ]
        },
    ]
    spans = cluster_ocr_lines(raw_lines)
    assert [s.text for s in spans] == ["提交申请", "发送 Submit"]
    assert spans[0].danger is True
    assert spans[1].danger is True
    assert spans[0].bbox == (10, 10, 96, 34)


def test_horizontal_gap_splits_toolbar_buttons_on_same_line():
    from cu.ocr import cluster_ocr_lines

    raw_lines = [
        {
            "words": [
                {"text": "文", "x": 10, "y": 10, "w": 18, "h": 20},
                {"text": "件", "x": 29, "y": 10, "w": 18, "h": 20},
                {"text": "编", "x": 130, "y": 10, "w": 18, "h": 20},
                {"text": "辑", "x": 149, "y": 10, "w": 18, "h": 20},
                {"text": "发", "x": 260, "y": 10, "w": 18, "h": 20},
                {"text": "送", "x": 279, "y": 10, "w": 18, "h": 20},
            ]
        }
    ]
    spans = cluster_ocr_lines(raw_lines)
    assert [s.text for s in spans] == ["文件", "编辑", "发送"]
    assert [s.danger for s in spans] == [False, False, True]
    assert spans[0].bbox == (10, 10, 47, 30)
    assert spans[1].bbox == (130, 10, 167, 30)
    assert spans[2].bbox == (260, 10, 297, 30)


def test_denied_sensitive_processes():
    for proc in (
        "1Password.exe",
        "Bitwarden.exe",
        "KeePassXC.exe",
        "LockApp.exe",
        "CredentialUIBroker.exe",
    ):
        assert gate.is_denied_process(proc) is True
    for proc in ("Weixin.exe", "Gemini.exe", "notepad.exe", ""):
        assert gate.is_denied_process(proc) is False


def test_live_winrt_ocr_warm_latency_and_danger_detection(tmp_path):
    from cu.ocr import cluster_ocr_lines, recognize_image

    img = Image.new("RGB", (480, 120), "white")
    draw = ImageDraw.Draw(img)
    font_path = Path(r"C:\Windows\Fonts\msyh.ttc")
    font = ImageFont.truetype(str(font_path), 28) if font_path.is_file() else ImageFont.load_default()
    draw.text((20, 30), "发送", fill="black", font=font)
    draw.text((190, 30), "Submit", fill="black", font=font)
    draw.text((340, 30), "测试", fill="black", font=font)
    img_path = tmp_path / "ocr_sample.png"
    img.save(img_path)

    # First call warms up worker; second measures warm latency.
    first = recognize_image(str(img_path))
    assert first["ok"] is True
    second = recognize_image(str(img_path))
    assert second["ok"] is True
    assert second["ms"] < 1500
    spans = cluster_ocr_lines(second["lines"])
    texts = [s.text for s in spans]
    assert any("发送" in t for t in texts)
    assert any("Submit" in t for t in texts)
    assert any(s.danger for s in spans if "发送" in s.text or "Submit" in s.text)
