from pathlib import Path

import pytest
from itsdangerous import URLSafeTimedSerializer

from chord_progression import ChordProgression
from melody import MelodySelection
from musicxml_parser import parse_score
from score_state import build, decode, restore


SAMPLE = Path(__file__).parent / "fixtures" / "simple_piano.musicxml"


def test_decode_allows_stale_state_to_be_replaced():
    serializer = URLSafeTimedSerializer("test-secret")

    assert decode(serializer, "not-a-token", "musicxml") is None
    with pytest.raises(ValueError, match="作業情報が無効または期限切れ"):
        decode(serializer, "not-a-token", "melody")


def test_restore_rebuilds_domain_objects_from_signed_state():
    score = parse_score(SAMPLE.read_bytes())
    selection = MelodySelection(score.notes)
    progression = ChordProgression.from_import(score.measures, score.harmonies)
    state = {
        "selection": selection.to_data(),
        "filename": "sample.musicxml",
        "filters": {},
        "progression": progression.to_data(),
        "estimate_state": None,
        "notation": score.notation,
        "fingering": None,
        "tab_editor": None,
        "tab_document": None,
        "arrangement": None,
        "project": None,
        "export_settings": None,
    }

    restored = restore(state)

    assert isinstance(restored["selection"], MelodySelection)
    assert isinstance(restored["progression"], ChordProgression)
    assert restored["filename"] == "sample.musicxml"


def test_build_uses_one_schema_for_score_editor_state():
    score = parse_score(SAMPLE.read_bytes())
    selection = MelodySelection(score.notes)
    progression = ChordProgression.from_import(score.measures, score.harmonies)

    state = build(selection, "sample.musicxml", progression=progression, notation=score.notation)

    assert set(state) == {
        "selection", "filename", "filters", "progression", "estimate_state",
        "notation", "fingering", "tab_editor", "tab_document", "arrangement",
        "project", "export_settings", "command_history",
    }
    assert state["filename"] == "sample.musicxml"
    assert state["filters"] == {}
    assert state["progression"] == progression.to_data()
