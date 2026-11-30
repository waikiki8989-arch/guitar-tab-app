"""Chromium check for the dedicated TAB editor's piano score strip."""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import app, pdf_tab_editor_token


def main():
    measures = [
        {'number': str(number), 'start': str((number - 1) * 4), 'duration': '4'}
        for number in range(1, 25)
    ]
    events = [
        {
            'event_id': f'event-{number}-{beat}', 'source_note_id': f'pdf-{number}-{beat}', 'role': 'melody',
            'start': str((number - 1) * 4 + beat / 4),
            'duration': '2' if number == 1 and beat == 0 else '1/4',
            'pitch': 'A2' if number == 1 and beat == 4 else 'E2',
            'source_pitch': 'A3' if number == 1 and beat == 4 else 'E3',
            'string': 5 if number == 1 and beat == 4 else 6, 'fret': 0,
            'tie': None, 'dots': 0, 'rest': False,
        }
        for number in range(1, 25) for beat in (range(0, 16) if number != 1 else (0, 8, 12))
    ]
    document = {
        'version': 1, 'end': '96', 'capo': 0, 'bpm': 100,
        'measures': measures, 'events': events,
    }
    token = pdf_tab_editor_token(document, 'pdf-tab.musicxml')
    server = make_server('127.0.0.1', 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/tab-editor?score_state={token}')
            page.locator('#dedicated-piano-score svg').first.wait_for()
            assert page.locator('#dedicated-piano-score svg').count() >= 1
            assert page.locator('#dedicated-piano-score').evaluate(
                '(element) => element.scrollHeight > 200 && element.scrollHeight < 500')
            assert page.locator('#dedicated-piano-scroll').evaluate(
                '(element) => element.scrollWidth > element.clientWidth')
            widths = page.locator('.dedicated-tab-line').first.locator('.dedicated-tab-cell').evaluate_all(
                '(elements) => elements.map(element => element.getBoundingClientRect().width)')
            assert widths[0] > widths[1] * 1.5
            assert page.locator('#tab-piano-score-data').text_content()
            assert page.locator('.dedicated-piano-note-hit').count() > 0
            assert page.locator('.dedicated-piano-note-hit[data-cursor-x]').count() > 0
            page.locator('.dedicated-piano-note-hit').first.click()
            assert '選択中：E2' in page.locator('#tab-selected-label').inner_text()
            page.locator('#tab-document-tie-toggle').click()
            page.wait_for_function(
                "document.getElementById('tab-document-tie').value === 'start'"
            )
            assert page.locator('#tab-playback-cursor-piano').count() == 1
            page.locator('#tab-document-play').click()
            page.wait_for_function(
                "getComputedStyle(document.getElementById('tab-playback-cursor-piano')).display === 'block'"
            )
            cursor_before = page.locator('#tab-playback-cursor-piano').evaluate(
                '(element) => element.style.left')
            page.wait_for_timeout(350)
            cursor_after = page.locator('#tab-playback-cursor-piano').evaluate(
                '(element) => element.style.left')
            assert cursor_after != cursor_before
            page.locator('#tab-document-stop').click()
            assert not errors, errors
            print('PASS: piano notation renders as one horizontally scrollable score')
            browser.close()
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
