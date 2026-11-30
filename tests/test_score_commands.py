from copy import deepcopy
from pathlib import Path

import pytest

from chord_progression import ChordProgression
from fingering import reconcile
from melody import MelodySelection
from musicxml_parser import parse_score
from score_commands import apply
from score_state import build


FIXTURES = Path(__file__).parent / "fixtures"


def editor_state(filename="score_playback.musicxml"):
    score = parse_score((FIXTURES / filename).read_bytes())
    selection = MelodySelection(score.notes).select(n.note_id for n in score.notes).confirm()
    fingering, _, error = reconcile(selection)
    assert error is None
    return build(selection, filename, progression=ChordProgression.from_import(score.measures, score.harmonies),
                 notation=score.notation, fingering=fingering)


def test_duration_command_is_atomic_and_supports_undo_redo():
    state = editor_state()
    original = deepcopy(state)

    changed, history, result = apply(state, {
        "type": "set_duration", "note_id": "note-1", "duration": "1/2",
    })

    assert result["changed"]
    note = next(n for n in changed["selection"]["notes"] if n["note_id"] == "note-1")
    assert note["duration"] == "1/2"
    restored, history, _ = apply(changed, {"type": "undo"}, history)
    assert restored["selection"] == original["selection"]
    redone, history, _ = apply(restored, {"type": "redo"}, history)
    assert redone["selection"] == changed["selection"]


def test_pitch_command_updates_note_and_keeps_editing_state_valid():
    state = editor_state()

    changed, _, result = apply(state, {
        "type": "set_pitch", "note_id": "note-1", "pitch": "D4",
    })

    assert result["changed"]
    assert next(n for n in changed["selection"]["notes"] if n["note_id"] == "note-1")["pitch"] == "D4"
    assert changed["fingering"] is not None


def test_position_command_accepts_a_valid_non_recommended_position():
    state = editor_state("guitar_fingering.musicxml")
    changed, _, _ = apply(state, {
        "type": "set_position", "note_id": "note-2", "position": [6, 24], "lock": True,
    })

    assert changed["fingering"]["locks"]["note-2"]["position"] == [6, 24]


def test_split_and_merge_commands_preserve_exact_rational_timing():
    state = editor_state()
    split, history, _ = apply(state, {
        "type": "split_note", "note_id": "note-1", "offset": "1/3",
    })
    split_notes = [n for n in split["selection"]["notes"]
                   if n["note_id"] == "note-1" or n["note_id"].startswith("note-1-split-")]
    assert [(n["start"], n["duration"], n["tie"]) for n in split_notes] == [
        ("0", "1/3", "start"), ("1/3", "2/3", "stop")]
    merged, _, _ = apply(split, {
        "type": "merge_notes", "note_ids": ["note-1", split_notes[1]["note_id"]],
    }, history)
    assert next(n for n in merged["selection"]["notes"] if n["note_id"] == "note-1")["duration"] == "1"


def test_duration_command_supports_non_triplet_tuplets():
    state = editor_state()
    changed, _, _ = apply(state, {
        "type": "set_duration", "note_id": "note-1", "duration": "1/5",
        "tuplet_actual": 5, "tuplet_normal": 4,
    })
    note = next(n for n in changed["selection"]["notes"] if n["note_id"] == "note-1")
    assert (note["duration"], note["tuplet_actual"], note["tuplet_normal"]) == ("1/5", 5, 4)


def test_chord_and_arrangement_commands_share_the_same_history():
    state = editor_state()
    measure_id = state["progression"]["measures"][0]["measure_id"]
    changed, history, _ = apply(state, {
        "type": "set_chord", "name": "Am", "measure_id": measure_id, "offset": "0",
    })
    changed, history, _ = apply(changed, {
        "type": "add_arrangement_note", "role": "bass", "measure_id": measure_id,
        "offset": "0", "duration": "1", "string": 6, "fret": 0,
    }, history)
    assert changed["arrangement"]["notes"]
    assert len(history["undo"]) == 2

    restored, history, _ = apply(changed, {"type": "undo"}, history)
    assert restored["arrangement"] is None
    restored, history, _ = apply(restored, {"type": "undo"}, history)
    assert restored["progression"] == state["progression"]


@pytest.mark.parametrize("command", [
    {"type": "set_duration", "note_id": "note-1", "duration": "0"},
    {"type": "set_duration", "note_id": "note-1", "duration": "999"},
    {"type": "set_pitch", "note_id": "note-1", "pitch": "not-a-pitch"},
    {"type": "set_tie", "note_id": "note-1", "tie": "invalid"},
    {"type": "unknown"},
])
def test_invalid_commands_do_not_mutate_state(command):
    state = editor_state()
    before = deepcopy(state)
    with pytest.raises(ValueError):
        apply(state, command)
    assert state == before
