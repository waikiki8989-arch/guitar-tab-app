"""Recognize one PDF page and adapt its score data for the web UI."""
from __future__ import annotations

import omr

from ..score.musicxml_parser import parse_score


def recognize_page(document, page_number):
    """Run OMR and MusicXML parsing for one 1-based PDF page number."""
    try:
        page = document.pages[page_number - 1]
    except (IndexError, TypeError) as exc:
        raise ValueError("認識対象ページの指定が不正です。") from exc
    if page_number < 1 or page_number > len(document.pages):
        raise ValueError("認識対象ページの指定が不正です。")
    return parse_score(omr.recognize_png(omr.png_from_data_url(page.image)))


def recognition_data(imported, page_number):
    """Build the compact recognition result consumed by the PDF preview."""
    notes = [{
        "measure": note.measure,
        "pitch": note.pitch,
        "start": str(note.start),
        "duration": str(note.duration),
        "staff": {"1": "右手", "2": "左手"}.get(note.staff, "未指定"),
        "voice": note.voice or "未指定",
        "confidence": None,
    } for note in imported.notes]
    return {
        "page": page_number,
        "notes": notes,
        "measures": imported.measures,
        "warnings": imported.notation.get("warnings", []),
    }


def key_fifths(notation):
    """Return the initial key signature used by the PDF TAB pipeline."""
    key_changes = [change for change in notation.get("changes", [])
                   if change.get("kind") == "key" and str(change.get("start")) in ("0", "0/1")]
    return key_changes[0].get("value", 0) if key_changes else 0
