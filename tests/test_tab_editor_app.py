from xml.etree import ElementTree as ET
from io import BytesIO
from fractions import Fraction
import pytest

from app import app, pdf_tab_editor_token
from guitar_tab.editor.tab_document import apply_command, from_musicxml, layout, playback_events, to_musicxml
from test_melody_app import state, token, submit, upload
from test_fingering_app import confirmed, finger


def tab(client, response, action, **fields):
    return client.post('/', data={'mode': 'tab_editor', 'tab_action': action,
                                  'score_state': token(response), **fields})


def test_tab_layout_preserves_leading_rests_and_elapsed_rhythm_widths():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '2', 'duration': '1', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '3', 'duration': '1', 'pitch': 'B3', 'string': 2, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    columns = layout(document)[0]['columns']
    assert [column['start'] for column in columns] == ['0', '2', '3']
    assert [column['width_percent'] for column in columns] == [50.0, 25.0, 25.0]
    assert columns[0]['events'] == []


def test_dedicated_musicxml_contains_standard_and_tab_staves():
    document = {
        'version': 1, 'end': '4', 'capo': 0,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [{'event_id': 'event-1', 'source_note_id': 'source-1', 'role': 'melody',
                    'start': '0', 'duration': '1', 'pitch': 'E4', 'string': 1, 'fret': 0,
                    'tie': None, 'dots': 0, 'rest': False}],
    }
    root = ET.fromstring(to_musicxml(document))
    assert root.findtext('.//attributes/staves') == '2'
    keyed = ET.fromstring(to_musicxml(document, key_fifths=-2))
    assert keyed.findtext('.//attributes/key/fifths') == '-2'
    assert root.find('.//note[staff="1"]/pitch/step').text == 'E'
    assert root.find('.//note[staff="2"]/notations/technical/fret').text == '0'
    staff_xml = ET.fromstring(to_musicxml(document, include_tab=False))
    assert staff_xml.find('.//attributes/staves') is None
    assert staff_xml.find('.//attributes/clef/sign').text == 'G'
    assert staff_xml.find('.//note[staff="2"]') is None
    piano_xml = ET.fromstring(to_musicxml(document, include_tab=False, piano=True))
    assert piano_xml.findtext('.//attributes/staves') == '2'
    assert piano_xml.findtext('.//clef[@number="1"]/sign') == 'G'
    assert piano_xml.findtext('.//clef[@number="2"]/sign') == 'F'


def test_dedicated_musicxml_splits_unusual_duration_into_tied_notes():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [{'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
                    'start': '0', 'duration': '5/2', 'pitch': 'E4', 'string': 1, 'fret': 0,
                    'tie': None, 'dots': 0, 'rest': False}],
    }
    root = ET.fromstring(to_musicxml(document, include_tab=False))
    notes = [note for note in root.findall('.//note[staff="1"]/pitch/..')]
    assert [note.findtext('duration') for note in notes] == ['4', '1']
    assert [note.findtext('type') for note in notes] == ['half', 'eighth']
    assert [note.find('tie').get('type') for note in notes] == ['start', 'stop']


def test_dedicated_musicxml_round_trips_variable_length_chords():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 120,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '2', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '1', 'pitch': 'B3', 'string': 2, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    restored = from_musicxml(to_musicxml(document).encode('utf-8'))
    assert [(event['start'], event['duration'], event['string']) for event in restored['events'][:2]] == [
        ('0', '2', 1), ('0', '1', 2),
    ]


def test_dedicated_musicxml_keeps_overlapping_notes_in_separate_voices():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'long', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '4', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'middle', 'source_note_id': None, 'role': 'bass',
             'start': '1', 'duration': '1', 'pitch': 'B3', 'string': 2, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'late', 'source_note_id': None, 'role': 'inner',
             'start': '2', 'duration': '1', 'pitch': 'G3', 'string': 3, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    root = ET.fromstring(to_musicxml(document, include_tab=False))
    cursors, previous, timeline = {}, {}, []
    for element in root.findall('part/measure/note'):
        voice = element.findtext('voice')
        stream = voice
        duration = Fraction(int(element.findtext('duration')), int(root.findtext('part/measure/attributes/divisions')))
        if element.find('chord') is not None:
            onset = previous[stream]
        else:
            onset = cursors.get(stream, Fraction(0))
            cursors[stream] = onset + duration
            previous[stream] = onset
        if element.find('pitch') is not None:
            timeline.append((element.findtext('pitch/step'), onset, voice))
    assert sorted((pitch, start) for pitch, start, _ in timeline) == [
        ('B', Fraction(1)), ('E', Fraction(0)), ('G', Fraction(2)),
    ]
    assert {voice for _, _, voice in timeline} == {'1', '2'}


def test_generated_tab_musicxml_opens_dedicated_editor():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '2', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '1', 'pitch': 'B3', 'string': 2, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    response = app.test_client().post('/', data={
        'mode': 'musicxml',
        'musicxml': (BytesIO(to_musicxml(document).encode('utf-8')), 'guitar-tab.musicxml'),
    })
    assert response.status_code == 302
    assert response.headers['Location'].startswith('/tab-editor?score_state=')
    editor = app.test_client().get(response.headers['Location'])
    assert editor.status_code == 200
    assert 'id="dedicated-tab-editor"' in editor.text
    assert 'id="dedicated-piano-score"' in editor.text
    assert 'tab-piano-score-data' in editor.text
    assert 'id="tab-document-dot-toggle"' in editor.text
    assert 'class="dedicated-edit-details"' in editor.text


def test_dedicated_editor_shows_key_and_capo():
    document = {
        'version': 1, 'end': '4', 'capo': 3, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [{'event_id': 'event-1', 'source_note_id': 'source-1', 'role': 'melody',
                    'start': '0', 'duration': '1', 'pitch': 'G2', 'source_pitch': 'G3',
                    'string': 6, 'fret': 0, 'tie': None, 'dots': 0, 'rest': False}],
    }
    token = pdf_tab_editor_token(document, 'pdf-tab', {
        'notation': {'changes': [{'kind': 'key', 'start': '0', 'value': 2}], 'warnings': []},
    })
    editor = app.test_client().get(f'/tab-editor?score_state={token}')
    assert 'Key: D（2♯）' in editor.text
    assert 'カポ：3フレット' in editor.text


def test_dedicated_musicxml_keeps_pdf_pitch_for_piano_staff_and_audio():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [{
            'event_id': 'event-1', 'source_note_id': 'pdf-1', 'role': 'melody',
            'start': '0', 'duration': '1', 'pitch': 'E2', 'source_pitch': 'E3',
            'string': 6, 'fret': 0, 'tie': None, 'dots': 0, 'rest': False,
        }],
    }
    root = ET.fromstring(to_musicxml(document))
    assert root.find('.//note[staff="1"]/pitch/octave').text == '3'
    assert root.find('.//note[staff="2"]/pitch/octave').text == '2'
    piano_root = ET.fromstring(to_musicxml(document, include_tab=False, piano=True))
    assert piano_root.find('.//note[staff="2"]/pitch/octave').text == '3'
    assert playback_events(document)[0]['midi'] == 40  # Guitar's E2, not the PDF's E3
    restored = from_musicxml(to_musicxml(document).encode('utf-8'))
    assert restored['events'][0]['pitch'] == 'E2'
    assert restored['events'][0]['source_pitch'] == 'E3'


def test_tab_bpm_is_editable_and_exported_to_musicxml():
    document = {
        'version': 1, 'end': '4', 'capo': 0,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [{'event_id': 'event-1', 'source_note_id': 'source-1', 'role': 'melody',
                    'start': '0', 'duration': '1', 'pitch': 'E4', 'string': 1, 'fret': 0,
                    'tie': None, 'dots': 0, 'rest': False}],
    }
    updated = apply_command(document, {'type': 'set_bpm', 'bpm': 140})
    assert updated['bpm'] == 140
    root = ET.fromstring(to_musicxml(updated))
    assert root.find('.//sound').attrib['tempo'] == '140'
    assert root.findtext('.//metronome/per-minute') == '140'
    with pytest.raises(ValueError, match='BPM'):
        apply_command(updated, {'type': 'set_bpm', 'bpm': 301})


def test_tab_note_details_update_start_dots_and_tie():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '1/2', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '3/4', 'duration': '1', 'pitch': 'E4', 'string': 1, 'fret': 0,
             'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    updated = apply_command(document, {'type': 'set_start', 'event_id': 'event-1', 'start': '1/4'})
    updated = apply_command(updated, {'type': 'set_start', 'event_id': 'event-2', 'start': '3/4'})
    updated = apply_command(updated, {'type': 'set_duration', 'event_id': 'event-1', 'duration': '1/2', 'dots': 1})
    updated = apply_command(updated, {'type': 'set_tie', 'event_id': 'event-1', 'tie': 'start'})
    event = updated['events'][0]
    assert (event['start'], event['duration'], event['dots'], event['tie']) == ('1/4', '1/2', 1, 'start')
    assert updated['events'][1]['tie'] == 'stop'


def test_piano_tie_uses_original_pitch_without_requiring_same_guitar_position():
    document = {
        'version': 1, 'end': '2', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '2'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '1', 'pitch': 'E2', 'source_pitch': 'E4',
             'string': 6, 'fret': 0, 'tie': None, 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '1', 'duration': '1', 'pitch': 'A2', 'source_pitch': 'E4',
             'string': 5, 'fret': 0, 'tie': None, 'dots': 0, 'rest': False},
        ],
    }
    updated = apply_command(document, {'type': 'set_tie', 'event_id': 'event-1',
                                       'tie': 'start', 'staff': 'piano'})
    assert updated['events'][0]['tie'] == 'start'
    assert updated['events'][1]['tie'] == 'stop'


def test_dedicated_musicxml_keeps_staffs_in_sync_and_writes_ties_on_both():
    document = {
        'version': 1, 'end': '4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '4'}],
        'events': [
            {'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
             'start': '0', 'duration': '2', 'pitch': 'E4', 'source_pitch': 'E5',
             'string': 1, 'fret': 0, 'tie': 'start', 'dots': 0, 'rest': False},
            {'event_id': 'event-2', 'source_note_id': None, 'role': 'melody',
             'start': '2', 'duration': '1', 'pitch': 'E4', 'source_pitch': 'E5',
             'string': 1, 'fret': 0, 'tie': 'stop', 'dots': 0, 'rest': False},
        ],
    }
    root = ET.fromstring(to_musicxml(document))
    for staff in ('1', '2'):
        notes = [note for note in root.findall(f'.//note[staff="{staff}"]') if note.find('pitch') is not None]
        assert [note.findtext('duration') for note in notes[:2]] == ['2', '1']
        assert [note.findtext('type') for note in notes[:2]] == ['half', 'quarter']
        assert [note.find('tie').get('type') for note in notes[:2]] == ['start', 'stop']


def test_dedicated_musicxml_preserves_multiple_dots_in_piano_staff():
    document = {
        'version': 1, 'end': '7/4', 'capo': 0, 'bpm': 100,
        'measures': [{'number': '1', 'start': '0', 'duration': '7/4'}],
        'events': [{'event_id': 'event-1', 'source_note_id': None, 'role': 'melody',
                    'start': '0', 'duration': '7/4', 'pitch': 'E2', 'source_pitch': 'E3',
                    'string': 6, 'fret': 0, 'tie': None, 'dots': 2, 'rest': False}],
    }
    root = ET.fromstring(to_musicxml(document, include_tab=False))
    note = root.find('.//note[pitch]')
    assert note.findtext('type') == 'quarter'
    assert len(note.findall('dot')) == 2
    assert note.findtext('duration') == '7'


def test_web_edit_undo_redo_and_select_leave_score_unchanged():
    client = app.test_client()
    response = confirmed(client)
    original = state(response)
    assert 'id="score-zoom-in"' in response.text
    assert 'id="score-zoom-out"' in response.text
    assert '表示倍率' in response.text
    note_id = original['selection']['notes'][1]['note_id']
    response = tab(client, response, 'select', note_id=note_id)
    assert 'id="tab-edit-form"' in response.text
    assert not state(response)['tab_editor']['undo']
    response = tab(client, response, 'choose', note_id=note_id, position='3:9')
    chosen = state(response)['fingering']
    assert chosen['locks'][note_id]['position'] == [3, 9]
    response = tab(client, response, 'undo')
    assert state(response)['fingering'] == original['fingering']
    response = tab(client, response, 'redo')
    assert state(response)['fingering'] == chosen
    response = tab(client, response, 'unlock', note_id=note_id)
    assert note_id not in state(response)['fingering']['locks']
    response = tab(client, response, 'undo')
    assert state(response)['fingering'] == chosen
    for key in ('selection', 'notation', 'progression'):
        assert state(response)[key] == original[key]


def test_history_resets_on_other_fingering_edits_melody_settings_and_upload():
    client = app.test_client()
    response = confirmed(client)
    note_id = state(response)['selection']['notes'][1]['note_id']
    response = tab(client, response, 'choose', note_id=note_id, position='3:9')
    edited = response
    response = finger(client, edited, 'calculate', max_fret='12', octave='0')
    assert not state(response)['tab_editor']['undo']
    response = finger(client, edited, 'unlock', note_id=note_id)
    assert not state(response)['tab_editor']['undo']
    response = submit(client, edited, f'remove:{note_id}')
    assert not state(response)['tab_editor']['undo']
    response = upload(client, 'score_playback.musicxml', score_state=token(edited))
    assert not state(response)['tab_editor']['undo']
    # Chord editing does not invalidate fingering history.
    response = client.post('/', data={'mode': 'progression', 'progression_action': 'save',
        'symbol_name': 'Am', 'measure_id': 'measure-1', 'offset': '0', 'score_state': token(edited)})
    assert state(response)['tab_editor']['undo'] == state(edited)['tab_editor']['undo']


def test_invalid_actions_are_atomic_and_unconfirmed_input_is_rejected():
    client = app.test_client()
    response = confirmed(client)
    before = state(response)
    result = tab(client, response, 'choose', note_id=before['selection']['notes'][0]['note_id'], position='1:0')
    assert '表示された弦・フレット' in result.text
    assert state(result) == before
    response = upload(client, 'score_playback.musicxml')
    result = tab(client, response, 'undo')
    assert 'メロディーを確定' in result.text
    assert state(result) == state(response)
    assert '先にMusicXML' in client.post('/', data={'mode': 'tab_editor'}).text
