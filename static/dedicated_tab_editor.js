(() => {
    const root = document.getElementById('dedicated-tab-editor');
    if (!root) return;
    const stateEl = document.getElementById('tab-document-data');
    let documentData = JSON.parse(stateEl.textContent);
    let stateToken = root.dataset.scoreState;
    let selected = null;
    let audioContext = null;
    let timers = [];
    const activeSources = new Set();
    let cursorFrame = null;
    let playbackStart = 0;
    let playbackBeat = .6;
    let playbackEnd = 0;

    const $ = id => document.getElementById(id);
    const status = message => { $('tab-document-status').textContent = message; };
    const eventById = id => documentData.events.find(event => event.event_id === id);

    function render() {
        root.querySelectorAll('.dedicated-tab-event').forEach(button => {
            button.classList.toggle('selected', button.dataset.eventId === selected);
        });
        const event = eventById(selected);
        $('tab-selected-label').textContent = event
            ? `選択中：${event.pitch || '休符'}・開始${event.start}・音価${event.duration}`
            : '未選択：TAB譜の数字をクリックしてください。';
        $('tab-document-bpm').value = documentData.bpm;
        const disabled = !event || event.rest;
        $('tab-document-string').disabled = disabled;
        $('tab-document-fret').disabled = disabled;
        $('tab-document-duration').disabled = !event;
        $('tab-document-apply').disabled = !event;
        $('tab-document-delete').disabled = !event;
        $('tab-document-rest').disabled = !event;
        if (event) {
            $('tab-document-string').value = String(event.string || 1);
            $('tab-document-fret').value = event.fret == null ? 0 : event.fret;
            $('tab-document-duration').value = event.duration;
        }
        renderFretboard(event);
    }

    function stopCursor() {
        if (cursorFrame !== null) cancelAnimationFrame(cursorFrame);
        cursorFrame = null;
        const cursor = $('tab-playback-cursor-tab');
        if (cursor) cursor.style.display = 'none';
    }

    function cursorPoints(containerId, selector) {
        const sheet = $(containerId);
        if (!sheet) return [];
        const sheetBox = sheet.getBoundingClientRect();
        const unique = new Map();
        sheet.querySelectorAll(selector).forEach(hit => {
            const start = Fraction(hit.dataset.start);
            const box = hit.getBoundingClientRect();
            if (!Number.isFinite(start) || unique.has(start)) return;
            unique.set(start, {start, x: box.left - sheetBox.left + sheet.scrollLeft + box.width / 2});
        });
        return [...unique.values()].sort((a, b) => a.start - b.start);
    }

    function cursorX(points, beat) {
        if (!points.length) return 0;
        if (beat <= points[0].start) return points[0].x;
        for (let index = 1; index < points.length; index += 1) {
            const left = points[index - 1];
            const right = points[index];
            if (beat <= right.start) {
                const ratio = (beat - left.start) / Math.max(.0001, right.start - left.start);
                return left.x + (right.x - left.x) * ratio;
            }
        }
        return points.at(-1).x;
    }

    function moveCursorIn(containerId, cursorId, selector, beat) {
        const sheet = $(containerId);
        const cursor = $(cursorId);
        if (!sheet || !cursor) return;
        const x = cursorX(cursorPoints(containerId, selector), beat);
        cursor.style.left = `${x}px`;
        cursor.style.display = 'block';
        if (x < sheet.scrollLeft + 12 || x > sheet.scrollLeft + sheet.clientWidth - 12) {
            sheet.scrollLeft = Math.max(0, x - sheet.clientWidth * .25);
        }
    }

    function moveCursor(beat) {
        moveCursorIn('dedicated-tab-scroll', 'tab-playback-cursor-tab', '.dedicated-tab-event', beat);
    }

    function animateCursor() {
        if (!audioContext) return;
        const beat = Math.max(0, (audioContext.currentTime - playbackStart) / playbackBeat);
        moveCursor(beat);
        if (beat < playbackEnd) cursorFrame = requestAnimationFrame(animateCursor);
        else stopCursor();
    }

    function startCursor(start, beat, end) {
        playbackStart = start;
        playbackBeat = beat;
        playbackEnd = end;
        stopCursor();
        animateCursor();
    }

    function renderFretboard(event) {
        const panel = $('guitar-fretboard-panel');
        const board = $('guitar-fretboard');
        if (!event) {
            panel.hidden = true;
            board.innerHTML = '';
            return;
        }
        panel.hidden = false;
        const targetMidi = event.pitch ? midi(event.pitch) : null;
        $('guitar-fretboard-pitch').textContent = event.rest ? '休符' : (event.pitch || '未変換');
        const labels = {1: '1弦 E4', 2: '2弦 B3', 3: '3弦 G3', 4: '4弦 D3', 5: '5弦 A2', 6: '6弦 E2'};
        const capo = Number(documentData.capo || 0);
        const openMidi = {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40};
        board.innerHTML = '';

        const header = document.createElement('div');
        header.className = 'fretboard-row fretboard-header';
        const empty = document.createElement('span');
        empty.className = 'fretboard-string-label';
        header.appendChild(empty);
        for (let fret = 0; fret <= 24; fret += 1) {
            const label = document.createElement('span');
            label.className = `fretboard-fret-label${fret === 0 ? ' open' : ''}`;
            label.textContent = fret === 0 ? '開放' : fret;
            header.appendChild(label);
        }
        board.appendChild(header);

        for (let string = 1; string <= 6; string += 1) {
            const row = document.createElement('div');
            row.className = 'fretboard-row';
            const label = document.createElement('span');
            label.className = 'fretboard-string-label';
            label.textContent = labels[string];
            row.appendChild(label);
            for (let fret = 0; fret <= 24; fret += 1) {
                const button = document.createElement('button');
                const noteMidi = openMidi[string] + fret + capo;
                button.type = 'button';
                button.className = `fretboard-fret${fret === 0 ? ' open' : ''}`;
                if (targetMidi != null && noteMidi === targetMidi) button.classList.add('same-pitch');
                if (!event.rest && event.string === string && event.fret === fret) button.classList.add('selected');
                button.textContent = pitchName(noteMidi);
                button.title = `${string}弦 ${fret === 0 ? '開放' : `${fret}フレット`}・${pitchName(noteMidi)}`;
                button.setAttribute('aria-label', button.title);
                button.addEventListener('click', () => safe(async () => {
                    previewGuitarMidi(noteMidi);
                    await command({type: 'set_position', event_id: selected, string, fret});
                }));
                row.appendChild(button);
            }
            board.appendChild(row);
        }
    }

    function drawGrid() {
        const labels = {1: 'e', 2: 'B', 3: 'G', 4: 'D', 5: 'A', 6: 'E'};
        root.querySelectorAll('.dedicated-measure').forEach(measure => {
            const number = measure.dataset.measure;
            const target = measure.querySelector('.dedicated-tab-lines');
            const source = documentData.measures.find(item => item.number === number);
            const events = documentData.events.filter(event => source &&
                Fraction(event.start) >= Fraction(source.start) && Fraction(event.start) < Fraction(source.start) + Fraction(source.duration));
            const starts = [...new Set(events.map(event => event.start))].sort((a, b) => Fraction(a) - Fraction(b));
            target.innerHTML = '';
            for (let string = 1; string <= 6; string += 1) {
                const line = document.createElement('div');
                line.className = 'dedicated-tab-line';
                line.innerHTML = `<span class="dedicated-string-label">${labels[string]}|</span>`;
                for (const start of starts) {
                    const cell = document.createElement('span');
                    cell.className = 'dedicated-tab-cell';
                    const same = events.filter(event => event.start === start && (event.string === string || (event.rest && string === 1) || (!event.rest && event.string == null && string === 1)));
                    if (same.length) {
                        const event = same[0];
                        const button = document.createElement('button');
                        button.type = 'button';
                        button.className = `dedicated-tab-event${event.event_id === selected ? ' selected' : ''}${event.rest ? ' rest' : ''}${!event.rest && event.string == null ? ' missing' : ''}`;
                        button.dataset.eventId = event.event_id;
                        button.dataset.start = event.start;
                        button.textContent = event.rest ? '𝄽' : (event.string == null ? '×' : event.fret);
                        button.setAttribute('aria-label', `${event.event_id}・${string}弦・${event.fret ?? (event.rest ? '休符' : '未変換')}`);
                        button.addEventListener('click', () => select(event.event_id));
                        cell.appendChild(button);
                    } else cell.textContent = '-';
                    line.appendChild(cell);
                }
                target.appendChild(line);
            }
        });
        render();
    }

    // Exact rational comparison for the bounded editor view.
    function Fraction(value) {
        const [a, b = '1'] = String(value).split('/');
        return Number(a) / Number(b);
    }

    async function command(command) {
        const response = await fetch('/api/tab/command', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({score_state: stateToken, command}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'TAB編集に失敗しました。');
        documentData = result.document;
        stateToken = result.state_token;
        selected = result.selected || selected;
        drawGrid();
        status('変更を反映しました。');
    }

    function select(eventId) {
        stop();
        selected = eventId;
        render();
        const event = eventById(eventId);
        if (event && !event.rest && event.pitch) previewGuitarNote(event.pitch);
        status(`${eventId}を選択中です。`);
    }

    async function safe(action) {
        try { await action(); } catch (error) { status(error.message); }
    }

    $('tab-document-apply').addEventListener('click', () => safe(async () => {
        const event = eventById(selected);
        if (!event) return;
        await command({type: 'set_position', event_id: selected,
            string: Number($('tab-document-string').value), fret: Number($('tab-document-fret').value)});
        await command({type: 'set_duration', event_id: selected, duration: $('tab-document-duration').value,
            dots: $('tab-document-duration').value.startsWith('3/') ? 1 : 0});
    }));
    $('tab-document-delete').addEventListener('click', () => safe(async () => {
        if (!selected) return;
        await command({type: 'delete_event', event_id: selected});
        selected = null;
        render();
    }));
    $('tab-document-rest').addEventListener('click', () => safe(async () => {
        if (!selected) return;
        const event = eventById(selected);
        if (!event) return;
        await command({type: 'set_rest', event_id: selected, rest: !event.rest,
            string: Number($('tab-document-string').value), fret: Number($('tab-document-fret').value)});
    }));
    $('tab-document-add').addEventListener('click', () => safe(async () => {
        await command({type: 'add_event', event: {
            event_id: null, source_note_id: null, role: 'melody',
            start: $('tab-document-add-start').value, duration: $('tab-document-add-duration').value,
            pitch: null, string: Number($('tab-document-add-string').value),
            fret: Number($('tab-document-add-fret').value), tie: null, dots: 0, rest: false,
        }});
        selected = documentData.events[documentData.events.length - 1].event_id;
        drawGrid();
    }));
    $('tab-document-add-rest').addEventListener('click', () => safe(async () => {
        await command({type: 'add_event', event: {
            event_id: null, source_note_id: null, role: 'melody',
            start: $('tab-document-add-start').value, duration: $('tab-document-add-duration').value,
            pitch: null, string: null, fret: null, tie: null, dots: 0, rest: true,
        }});
        selected = documentData.events[documentData.events.length - 1].event_id;
        drawGrid();
    }));
    $('tab-document-undo').addEventListener('click', () => safe(() => command({type: 'undo'})));
    $('tab-document-redo').addEventListener('click', () => safe(() => command({type: 'redo'})));
    $('tab-document-bpm-apply').addEventListener('click', () => safe(async () => {
        const bpm = Number($('tab-document-bpm').value);
        await command({type: 'set_bpm', bpm});
        status(`BPMを${bpm}に変更しました。`);
    }));

    $('tab-document-save').addEventListener('click', () => safe(async () => {
        const response = await fetch('/tab-editor/project', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({score_state: stateToken})});
        if (!response.ok) throw new Error((await response.json()).error || 'プロジェクト保存に失敗しました。');
        const blob = await response.blob();
        const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'guitar-tab.guitar-tab.json'; link.click();
        status('プロジェクトを保存しました。');
    }));
    $('tab-document-xml').addEventListener('click', () => safe(async () => {
        const response = await fetch('/tab-editor/musicxml', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({score_state: stateToken})});
        if (!response.ok) throw new Error((await response.json()).error || 'MusicXML出力に失敗しました。');
        const blob = await response.blob();
        const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'guitar-tab.musicxml'; link.click();
        status('MusicXMLを出力しました。');
    }));
    $('tab-document-print').addEventListener('click', () => window.print());

    function audio() {
        audioContext ||= new (window.AudioContext || window.webkitAudioContext)();
        if (audioContext.state === 'suspended') audioContext.resume();
        return audioContext;
    }

    function registerSource(source) {
        activeSources.add(source);
        source.onended = () => activeSources.delete(source);
        return source;
    }

    // A short additive, filtered triangle-wave voice gives the TAB editor a
    // plucked-string character without requiring an external soundfont.
    function playGuitarMidi(noteMidi, when, duration) {
        const context = audio();
        const end = when + Math.max(.18, duration);
        const filter = context.createBiquadFilter();
        const output = context.createGain();
        filter.type = 'lowpass';
        filter.frequency.setValueAtTime(3600, when);
        filter.frequency.exponentialRampToValueAtTime(900, end);
        filter.Q.value = .7;
        output.gain.setValueAtTime(.0001, when);
        output.gain.exponentialRampToValueAtTime(.2, when + .008);
        output.gain.exponentialRampToValueAtTime(.0001, end);
        filter.connect(output).connect(context.destination);
        const frequency = 440 * Math.pow(2, (noteMidi - 69) / 12);
        for (const partial of [{ratio: 1, type: 'triangle', level: 1},
            {ratio: 2, type: 'sine', level: .32}, {ratio: 3, type: 'sine', level: .12}]) {
            const oscillator = registerSource(context.createOscillator());
            const partialGain = context.createGain();
            oscillator.type = partial.type;
            oscillator.frequency.setValueAtTime(frequency * partial.ratio, when);
            partialGain.gain.value = partial.level;
            oscillator.connect(partialGain).connect(filter);
            oscillator.start(when);
            oscillator.stop(end + .05);
        }
    }

    function previewGuitarMidi(noteMidi) {
        try {
            stopSources();
            playGuitarMidi(noteMidi, audio().currentTime + .01, .75);
        } catch (error) {
            status(`音を再生できませんでした：${error.message}`);
        }
    }

    function previewGuitarNote(pitch) {
        if (pitch) previewGuitarMidi(midi(pitch));
    }

    function stopSources() {
        const sources = [...activeSources];
        activeSources.clear();
        sources.forEach(source => {
            try { source.stop(); } catch (_) { /* already stopped */ }
        });
    }

    function stop(announce = true) {
        timers.forEach(timer => clearTimeout(timer));
        timers = [];
        stopSources();
        stopCursor();
        $('tab-document-stop').disabled = true;
        if (announce) status('再生を停止しました。');
    }
    $('tab-document-stop').addEventListener('click', stop);
    $('tab-document-play').addEventListener('click', () => {
        stop(false);
        const context = audio();
        const start = context.currentTime + .03;
        const beat = 60 / Number(documentData.bpm || 100);
        for (const event of documentData.events.filter(event => !event.rest && event.pitch).sort((a, b) => Fraction(a.start) - Fraction(b.start))) {
            playGuitarMidi(midi(event.pitch), start + Fraction(event.start) * beat,
                Math.max(.08, Fraction(event.duration) * beat));
        }
        $('tab-document-stop').disabled = false;
        status('再生中です。');
        startCursor(start, beat, Fraction(documentData.end));
        timers.push(setTimeout(() => {
            stopCursor();
            $('tab-document-stop').disabled = true;
            status('再生が終わりました。');
        }, (Fraction(documentData.end) * beat + .2) * 1000));
    });

    function midi(pitch) {
        const match = /^([A-G])([#b]?)(-?\d+)$/.exec(pitch);
        const pcs = {C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11};
        return (Number(match[3]) + 1) * 12 + pcs[match[1]] + (match[2] === '#' ? 1 : match[2] === 'b' ? -1 : 0);
    }

    function pitchName(value) {
        const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
        return `${names[((value % 12) + 12) % 12]}${Math.floor(value / 12) - 1}`;
    }

    document.addEventListener('keydown', event => {
        if (!selected || event.target.matches('input, select, textarea')) return;
        const input = $('tab-document-fret');
        if (/^\d$/.test(event.key)) { input.value = `${input.value === '0' ? '' : input.value}${event.key}`.slice(-2); event.preventDefault(); }
        else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') { input.value = Math.max(0, Math.min(24, Number(input.value || 0) + (event.key === 'ArrowUp' ? 1 : -1))); event.preventDefault(); }
        else if (event.key === 'Enter') { $('tab-document-apply').click(); event.preventDefault(); }
        else if (event.key === 'Escape') render();
        else if (event.key === 'Delete') $('tab-document-delete').click();
    });
    $('tab-document-string').addEventListener('change', () => {
        const fret = Number($('tab-document-fret').value);
        if (selected && Number.isInteger(fret)) previewGuitarMidi({1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}[Number($('tab-document-string').value)] + fret + Number(documentData.capo || 0));
    });
    $('tab-document-fret').addEventListener('change', () => {
        const fret = Number($('tab-document-fret').value);
        if (selected && Number.isInteger(fret)) previewGuitarMidi({1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}[Number($('tab-document-string').value)] + fret + Number(documentData.capo || 0));
    });
    root.querySelectorAll('.dedicated-tab-event').forEach(button => button.addEventListener('click', () => select(button.dataset.eventId)));
    render();
})();
