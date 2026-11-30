"""Validated, undoable commands for the main score editor.

The existing HTML forms remain supported, but new interactive editors can use
this module as their single state transition boundary. Commands operate on
the serialized score state so the same result can be signed, saved, restored,
and exported without duplicating editor logic in JavaScript.
"""
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction

from music21.pitch import Pitch

from ..guitar import arrangement
from ..guitar.fingering import apply_action, reconcile
from ..score.chord_progression import ChordProgression
from ..score.melody import MelodySelection
from ..score.musicxml_parser import ScoreNote


HISTORY_LIMIT = 30
EDITABLE_FIELDS = ("selection", "progression", "fingering", "arrangement")
TIE_VALUES = (None, "start", "stop", "continue")


def empty_history():
    return {"undo": [], "redo": []}


def _snapshot(state):
    return {field: deepcopy(state.get(field)) for field in EDITABLE_FIELDS}


def _restore(state, snapshot):
    state = deepcopy(state)
    for field in EDITABLE_FIELDS:
        state[field] = deepcopy(snapshot.get(field))
    return state


def _history(value):
    if value is None:
        return empty_history()
    if type(value) is not dict or set(value) != {"undo", "redo"}:
        raise ValueError("編集履歴の形式が不正です。")
    if any(type(value[key]) is not list or len(value[key]) > HISTORY_LIMIT for key in value):
        raise ValueError("編集履歴の件数が上限を超えています。")
    return deepcopy(value)


def _fraction(value, label, *, positive=False):
    try:
        result = Fraction(value)
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"{label}は数値または分数で指定してください。") from exc
    if positive and result <= 0:
        raise ValueError(f"{label}は0より大きい値を指定してください。")
    return result


def _tuplet(command, current_actual=None, current_normal=None):
    """Validate an optional actual:normal tuplet ratio."""
    if 'tuplet_actual' not in command and 'tuplet_normal' not in command:
        return current_actual, current_normal
    actual, normal = command.get('tuplet_actual'), command.get('tuplet_normal')
    if actual in ('', None) and normal in ('', None):
        return None, None
    try:
        actual, normal = int(actual), int(normal)
    except (TypeError, ValueError) as exc:
        raise ValueError('連符の比率は整数で指定してください。') from exc
    if not 2 <= actual <= 12 or not 1 <= normal <= 12 or actual == normal:
        raise ValueError('連符の比率は2〜12の異なる整数で指定してください。')
    return actual, normal


def _note(selection, note_id):
    return next((note for note in selection.notes if note.note_id == note_id), None)


def _same_stream(a, b):
    return (a.part_id, a.staff, a.voice) == (b.part_id, b.staff, b.voice)


def _validate_note_timing(selection, changed, *, ignore_id, score_end=None):
    if changed.start < 0 or changed.duration <= 0:
        raise ValueError("音符の開始位置と長さは0以上で指定してください。")
    if score_end is not None and changed.start + changed.duration > score_end:
        raise ValueError("音符の終了位置が楽譜の範囲を超えています。")
    ignored = {ignore_id} if isinstance(ignore_id, str) else set(ignore_id)
    for note in selection.notes:
        if note.note_id in ignored or not _same_stream(changed, note):
            continue
        if changed.start < note.start + note.duration and note.start < changed.start + changed.duration:
            raise ValueError("同じパート・譜表・声部の音符と発音時間が重なります。")


def _update_note(selection, note_id, updater, *, score_end=None):
    note = _note(selection, note_id)
    if note is None:
        raise ValueError("編集する音符が見つかりません。")
    changed = updater(note)
    _validate_note_timing(selection, changed, ignore_id=note_id, score_end=score_end)
    notes = tuple(changed if item.note_id == note_id else item for item in selection.notes)
    return replace(selection, notes=notes)


def _validate_tie(selection, changed):
    if changed.tie not in ("start", "continue") and changed.tie not in ("stop", None):
        raise ValueError("タイの種類が不正です。")
    same = [note for note in selection.notes
            if note.note_id != changed.note_id and _same_stream(changed, note)
            and note.pitch == changed.pitch]
    if changed.tie in ("start", "continue") and not any(
            note.start == changed.start + changed.duration for note in same):
        raise ValueError("タイの次の音符が見つかりません。")
    if changed.tie in ("stop", "continue") and not any(
            note.start + note.duration == changed.start for note in same):
        raise ValueError("タイの前の音符が見つかりません。")


def _new_note_id(selection, base):
    used = {note.note_id for note in selection.notes}
    index = 1
    candidate = f"{base}-split-{index}"
    while candidate in used:
        index += 1
        candidate = f"{base}-split-{index}"
    return candidate


def _pitch_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 16:
        raise ValueError("音高はC4、F#4のように指定してください。")
    try:
        pitch = Pitch(value.strip().replace("b", "-"))
        if pitch.midi is None or int(pitch.midi) != pitch.midi:
            raise ValueError
    except Exception as exc:
        raise ValueError("音高はC4、F#4のように指定してください。") from exc
    return pitch.nameWithOctave.replace("-", "b")


def _require_progression(state):
    if state.get("progression") is None:
        raise ValueError("コード進行がない楽譜は編集できません。")
    return ChordProgression.from_data(state["progression"])


def _apply_one(state, command):
    if type(command) is not dict or not isinstance(command.get("type"), str):
        raise ValueError("編集コマンドの形式が不正です。")
    kind = command["type"]
    updated = deepcopy(state)
    selection = MelodySelection.from_data(updated["selection"])

    if kind == "set_position":
        if updated.get("fingering") is None:
            raise ValueError("先にメロディーを確定してください。")
        note_id = command.get("note_id")
        position = command.get("position")
        if not isinstance(position, (list, tuple)) or len(position) != 2:
            raise ValueError("弦・フレット位置は2つの整数で指定してください。")
        form = {
            "note_id": note_id,
            "position": f"{position[0]}:{position[1]}",
            "lock": "yes" if command.get("lock") else "",
        }
        updated["fingering"] = apply_action(selection, updated["fingering"], "choose", form)
        return updated

    if kind == "unlock_position":
        if updated.get("fingering") is None:
            raise ValueError("先にメロディーを確定してください。")
        updated["fingering"] = apply_action(selection, updated["fingering"], "unlock", {
            "note_id": command.get("note_id"),
        })
        return updated

    if kind in ("set_duration", "set_start", "set_tie"):
        note_id = command.get("note_id")
        current = _note(selection, note_id)
        if current is None:
            raise ValueError("編集する音符が見つかりません。")
        progression = _require_progression(updated)
        if kind == "set_duration":
            duration = _fraction(command.get("duration"), "音符の長さ", positive=True)
            try:
                dots = int(command.get("dots", current.dots))
            except (TypeError, ValueError) as exc:
                raise ValueError("付点の数が不正です。") from exc
            if dots not in (0, 1, 2):
                raise ValueError("付点の数が不正です。")
            start = (_fraction(command.get("start"), "音符の開始位置")
                     if "start" in command else current.start)
            tie = (command.get("tie") if "tie" in command else current.tie)
            if tie == "":
                tie = None
            if tie not in TIE_VALUES:
                raise ValueError("タイの種類が不正です。")
            tuplet_actual, tuplet_normal = _tuplet(command, current.tuplet_actual, current.tuplet_normal)
            changed = replace(current, start=start, duration=duration, dots=dots, tie=tie,
                              tuplet_actual=tuplet_actual, tuplet_normal=tuplet_normal)
            if tie is not None:
                _validate_tie(selection, changed)
        elif kind == "set_start":
            changed = replace(current, start=_fraction(command.get("start"), "音符の開始位置"))
        else:
            tie = command.get("tie")
            if tie not in TIE_VALUES:
                raise ValueError("タイの種類が不正です。")
            changed = replace(current, tie=tie)
            _validate_tie(selection, changed)
        updated["selection"] = _update_note(selection, note_id, lambda _: changed,
                                             score_end=progression.end).to_data()
        # Existing automatic fingering depends on timing and must be rebuilt;
        # locked positions are retained and revalidated by reconcile.
        if updated.get("fingering") is not None:
            changed_selection = MelodySelection.from_data(updated["selection"])
            updated["fingering"], _, _ = reconcile(changed_selection, updated["fingering"])
        return updated

    if kind == "set_pitch":
        note_id = command.get("note_id")
        changed_pitch = _pitch_name(command.get("pitch"))
        updated["selection"] = _update_note(
            selection, note_id, lambda current: replace(current, pitch=changed_pitch)
        ).to_data()
        if updated.get("fingering") is not None:
            changed_selection = MelodySelection.from_data(updated["selection"])
            updated["fingering"], _, _ = reconcile(changed_selection, updated["fingering"])
        return updated

    if kind == "split_note":
        note_id = command.get("note_id")
        current = _note(selection, note_id)
        if current is None:
            raise ValueError("分割する音符が見つかりません。")
        offset = _fraction(command.get("offset"), "分割位置", positive=True)
        if offset >= current.duration:
            raise ValueError("分割位置は音符の長さより前に指定してください。")
        progression = _require_progression(updated)
        incoming = current.tie in ("stop", "continue")
        outgoing = current.tie in ("start", "continue")
        first_tie = "continue" if incoming else "start"
        second_tie = "continue" if outgoing else "stop"
        first = replace(current, duration=offset, tie=first_tie)
        second = replace(current, note_id=_new_note_id(selection, note_id),
                         start=current.start + offset, duration=current.duration - offset, tie=second_tie)
        _validate_note_timing(selection, first, ignore_id=note_id, score_end=progression.end)
        _validate_note_timing(selection, second, ignore_id=note_id, score_end=progression.end)
        notes = []
        for note in selection.notes:
            if note.note_id == note_id:
                notes.extend((first, second))
            else:
                notes.append(note)
        changed_selection = replace(selection, notes=tuple(notes),
                                    selected_ids=selection.selected_ids | ({second.note_id} if note_id in selection.selected_ids else set()))
        updated["selection"] = changed_selection.to_data()
        if updated.get("fingering") is not None:
            updated["fingering"], _, _ = reconcile(changed_selection, updated["fingering"])
        return updated

    if kind == "merge_notes":
        ids = command.get("note_ids")
        if not isinstance(ids, (list, tuple)) or len(ids) != 2 or ids[0] == ids[1]:
            raise ValueError("結合する音符を2つ選択してください。")
        first, second = (_note(selection, note_id) for note_id in ids)
        if first is None or second is None:
            raise ValueError("結合する音符が見つかりません。")
        if not _same_stream(first, second) or first.pitch != second.pitch:
            raise ValueError("結合する音符は同じ音高・パート・譜表・声部にしてください。")
        first, second = sorted((first, second), key=lambda note: note.start)
        if first.start + first.duration != second.start:
            raise ValueError("結合する音符は隣り合っている必要があります。")
        progression = _require_progression(updated)
        incoming = first.tie in ("stop", "continue")
        outgoing = second.tie in ("start", "continue")
        merged_tie = "continue" if incoming and outgoing else "stop" if incoming else "start" if outgoing else None
        merged = replace(first, duration=first.duration + second.duration, tie=merged_tie)
        _validate_note_timing(selection, merged, ignore_id=(first.note_id, second.note_id),
                              score_end=progression.end)
        notes = tuple(merged if note.note_id == first.note_id else note
                      for note in selection.notes if note.note_id != second.note_id)
        selected_ids = (selection.selected_ids - {second.note_id}) | ({first.note_id} if second.note_id in selection.selected_ids else set())
        changed_selection = replace(selection, notes=notes, selected_ids=selected_ids)
        updated["selection"] = changed_selection.to_data()
        if updated.get("fingering") is not None:
            updated["fingering"], _, _ = reconcile(changed_selection, updated["fingering"])
        return updated

    if kind == "add_note":
        progression = _require_progression(updated)
        pitch = command.get("pitch")
        if not isinstance(pitch, str) or not pitch.strip():
            raise ValueError("追加する音符の音名を指定してください。")
        note_id = command.get("note_id") or _new_note_id(selection, "note")
        if _note(selection, note_id) is not None:
            raise ValueError("追加する音符IDがすでに存在します。")
        template = selection.notes[0] if selection.notes else None
        start = _fraction(command.get("start"), "音符の開始位置")
        duration = _fraction(command.get("duration"), "音符の長さ", positive=True)
        if template is None:
            raise ValueError("元になるパート情報がないため、音符を追加できません。")
        try:
            dots = int(command.get('dots', 0))
        except (TypeError, ValueError) as exc:
            raise ValueError('付点の数が不正です。') from exc
        if dots not in (0, 1, 2):
            raise ValueError('付点の数が不正です。')
        tuplet_actual, tuplet_normal = _tuplet(command)
        added = ScoreNote(pitch.strip(), start, duration,
                          command.get("part_id", template.part_id),
                          command.get("part_name", template.part_name),
                          command.get("staff", template.staff), command.get("voice", template.voice),
                          command.get("measure", template.measure), note_id,
                          command.get("tie"), command.get("note_type"), dots,
                          tuplet_actual, tuplet_normal, command.get("accidental"))
        _validate_note_timing(selection, added, ignore_id=note_id, score_end=progression.end)
        changed_selection = replace(selection, notes=selection.notes + (added,),
                                    selected_ids=selection.selected_ids | ({note_id} if command.get("selected") else set()))
        updated["selection"] = changed_selection.to_data()
        return updated

    if kind == "delete_note":
        note_id = command.get("note_id")
        if _note(selection, note_id) is None:
            raise ValueError("削除する音符が見つかりません。")
        changed_selection = replace(selection,
                                    notes=tuple(note for note in selection.notes if note.note_id != note_id),
                                    selected_ids=selection.selected_ids - {note_id}, confirmed=False)
        updated["selection"] = changed_selection.to_data()
        updated["fingering"] = None
        updated["arrangement"] = None
        return updated

    if kind in ("set_chord", "delete_chord"):
        progression = _require_progression(updated)
        if kind == "delete_chord":
            updated["progression"] = progression.delete(command.get("event_id")).to_data()
        else:
            updated["progression"] = progression.save(
                command.get("name", command.get("symbol_name", "")), command.get("measure_id"),
                command.get("offset", "0"), command.get("event_id", "")).to_data()
        return updated

    if kind in ("add_arrangement_note", "update_arrangement_note", "delete_arrangement_note"):
        progression = _require_progression(updated)
        if updated.get("fingering") is None:
            raise ValueError("先にメロディーの運指を確定してください。")
        fingering, rows, error = reconcile(selection, updated["fingering"])
        if error:
            raise ValueError(error)
        current = updated.get("arrangement")
        action = {"add_arrangement_note": "save", "update_arrangement_note": "save",
                  "delete_arrangement_note": "delete"}[kind]
        form = {
            "arr_note_id": command.get("note_id", "") if kind != "add_arrangement_note" else "",
            "role": command.get("role", "bass"),
            "measure_id": command.get("measure_id", ""),
            "offset": command.get("offset", "0"),
            "duration": command.get("duration", "1"),
            "string": command.get("string", 6),
            "fret": command.get("fret", 0),
        }
        updated["arrangement"] = arrangement.act(current, selection, fingering, progression, rows, action, form)
        return updated

    raise ValueError("編集コマンドの種類が不正です。")


def apply(state, command, history=None):
    """Apply one command and return ``(state, history, result)`` atomically."""
    history = _history(history)
    if type(state) is not dict:
        raise ValueError("編集状態の形式が不正です。")
    kind = command.get("type") if isinstance(command, dict) else None
    if kind in ("undo", "redo"):
        source, destination = ("undo", "redo") if kind == "undo" else ("redo", "undo")
        if not history[source]:
            raise ValueError("戻せる編集がありません。")
        current = _snapshot(state)
        history[destination].append(current)
        snapshot = history[source].pop()
        return _restore(state, snapshot), history, {"type": kind, "changed": True}

    before = _snapshot(state)
    updated = _apply_one(state, command)
    after = _snapshot(updated)
    if before != after:
        history["undo"] = (history["undo"] + [before])[-HISTORY_LIMIT:]
        history["redo"] = []
    return updated, history, {"type": kind, "changed": before != after}
