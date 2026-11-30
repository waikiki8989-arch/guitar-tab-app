from app import app, state_serializer
from test_melody_app import state, submit, token, upload


def confirmed(client):
    response = submit(client, upload(client, "score_playback.musicxml"), "bulk")
    return submit(client, response, "confirm")


def command(client, response, value):
    result = client.post("/api/score/command", json={
        "score_state": token(response), "command": value,
    })
    assert result.status_code == 200, result.text
    return result


def test_command_api_updates_state_and_preserves_common_history():
    client = app.test_client()
    response = confirmed(client)
    note_id = state(response)["selection"]["notes"][0]["note_id"]
    assert 'id="score-rhythm-editor"' in response.text
    assert 'score_editor.js' in response.text
    assert 'id="score-editor-pitch"' in response.text
    assert 'data-note-duration="1/2"' in response.text

    changed = command(client, response, {
        "type": "set_duration", "note_id": note_id, "duration": "1/2",
    })
    changed_state = state_serializer().loads(changed.json["state_token"])
    note = next(n for n in changed_state["selection"]["notes"] if n["note_id"] == note_id)
    assert note["duration"] == "1/2"
    assert len(changed.json["history"]["undo"]) == 1
    assert changed.json["preview"]["xml"]
    assert changed.json["preview_error"] is None

    undone = client.post("/api/score/command", json={
        "score_state": changed.json["state_token"], "command": {"type": "undo"},
    })
    assert undone.status_code == 200
    undone_state = state_serializer().loads(undone.json["state_token"])
    original = next(n for n in undone_state["selection"]["notes"] if n["note_id"] == note_id)
    assert original["duration"] != "1/2"

    redone = client.post("/api/score/command", json={
        "score_state": undone.json["state_token"], "command": {"type": "redo"},
    })
    assert redone.status_code == 200
    redone_state = state_serializer().loads(redone.json["state_token"])
    assert next(n for n in redone_state["selection"]["notes"] if n["note_id"] == note_id)["duration"] == "1/2"


def test_command_api_rejects_invalid_command_without_exposing_a_new_state():
    client = app.test_client()
    response = confirmed(client)
    before = state(response)
    result = client.post("/api/score/command", json={
        "score_state": token(response),
        "command": {"type": "set_duration", "note_id": "missing", "duration": "1"},
    })
    assert result.status_code == 400
    assert state(response) == before


def test_command_api_updates_chords_and_direct_arrangement_preview():
    client = app.test_client()
    response = confirmed(client)
    current = response
    progression = state(current)['progression']
    measure_id = progression['measures'][0]['measure_id']

    changed = command(client, current, {
        'type': 'set_chord', 'name': 'Am', 'measure_id': measure_id, 'offset': '0',
    })
    assert changed.json['progression']['events'][0]['symbol']['name'] == 'Am'
    assert any(item['name'] == 'Am' for item in changed.json['preview']['chord_map'])

    # Continue through the API token without relying on HTML re-rendering.
    added = client.post('/api/score/command', json={
        'score_state': changed.json['state_token'],
        'command': {'type': 'add_arrangement_note', 'role': 'bass', 'measure_id': measure_id,
                    'offset': '0', 'duration': '1', 'string': 6, 'fret': 0},
    })
    assert added.status_code == 200
    assert added.json['arrangement']['notes'][0]['role'] == 'bass'
    assert added.json['preview']['arrangement'] is True
    assert any(item['role'] == 'bass' for item in added.json['preview']['note_map'])
