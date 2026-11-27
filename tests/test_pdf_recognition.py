from pathlib import Path
from types import SimpleNamespace

import pytest

import pdf_recognition
from musicxml_parser import parse_score


SAMPLE = Path(__file__).parent / "fixtures" / "simple_piano.musicxml"


def test_recognition_data_preserves_note_rows_and_warnings():
    imported = parse_score(SAMPLE.read_bytes())

    result = pdf_recognition.recognition_data(imported, 2)

    assert result["page"] == 2
    assert result["notes"][0] == {
        "measure": "1",
        "pitch": "C4",
        "start": "0",
        "duration": "1",
        "staff": "右手",
        "voice": "1",
        "confidence": None,
    }
    assert result["measures"] == imported.measures
    assert result["warnings"] == imported.notation.get("warnings", [])


def test_recognize_page_runs_omr_for_selected_page(monkeypatch):
    calls = []
    document = SimpleNamespace(pages=(SimpleNamespace(image="data:image"),))
    monkeypatch.setattr(pdf_recognition.omr, "png_from_data_url",
                        lambda image: calls.append(("decode", image)) or b"png")
    monkeypatch.setattr(pdf_recognition.omr, "recognize_png",
                        lambda image: calls.append(("recognize", image)) or SAMPLE.read_bytes())

    imported = pdf_recognition.recognize_page(document, 1)

    assert imported.notes
    assert calls == [("decode", "data:image"), ("recognize", b"png")]


@pytest.mark.parametrize("page_number", [0, 2, "bad"])
def test_recognize_page_rejects_invalid_page(page_number):
    document = SimpleNamespace(pages=(SimpleNamespace(image="data:image"),))

    with pytest.raises(ValueError, match="認識対象ページの指定が不正です"):
        pdf_recognition.recognize_page(document, page_number)
