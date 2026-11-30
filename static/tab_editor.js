/* OSMD 2.1.2 adapter: rhythmic TAB and original-note selection across both parts. */
const tabConverter = opensheetmusicdisplay.VexFlowConverter;
const createTabNote = tabConverter.CreateTabNote;
tabConverter.CreateTabNote = function (...args) {
    const note = createTabNote.apply(this, args);
    note.render_options.draw_stem = true;
    note.render_options.draw_dots = true;
    note.setStemDirection(-1);
    return note;
};

class TabEditor {
    constructor(data, osmd) {
        this.data = data;
        this.osmd = osmd;
        this.byTime = new Map(data.note_map.map(note => [`${note.voice || 1}:${note.start.toFixed(7)}`, note]));
        this.selected = document.querySelector('#arr-edit-form input[name=arr_note_id]')?.value ||
            document.querySelector('#tab-edit-form input[name=note_id]')?.value;
        const render = osmd.render.bind(osmd);
        osmd.render = (...args) => { render(...args); this.decorate(); };
        this.decorate();
    }

    setData(data) {
        this.data = data;
        this.osmd = window.scorePlayer?.osmd || this.osmd;
        this.byTime = new Map(data.note_map.map(note => [`${note.voice || 1}:${note.start.toFixed(7)}`, note]));
        window.fretboardEditor?.setData(data);
        this.decorate();
    }

    select(noteId) {
        window.scorePlayer?.stop();
        if (window.scoreEditor?.isAddMode?.() || window.scoreDirectEditor?.isPositionAddMode?.()) return;
        if (this.data.arrangement && this.data.note_map.some(n => n.note_id === noteId && n.role !== 'melody')) {
            if (window.scoreDirectEditor) {
                window.scoreDirectEditor.selectArrangement(noteId);
                return;
            }
            document.getElementById('arr-select-id').value = noteId;
            document.getElementById('arr-select-form').requestSubmit(document.getElementById('arr-select-submit'));
            return;
        }
        if (window.fretboardEditor) {
            window.fretboardEditor.selectNote(noteId);
            if (window.scoreEditor?.isAddMode?.()) return;
        }
        document.getElementById('tab-note-id').value = noteId;
        document.getElementById('tab-select-form').requestSubmit(document.getElementById('tab-select-submit'));
    }

    decorate() {
        const sheet = document.getElementById('score-sheet');
        sheet.querySelectorAll('.tab-hit, .tab-rest-copy, .tab-rhythm, .tab-duration-handle').forEach(el => el.remove());
        for (const measures of this.osmd.GraphicSheet.MeasureList) {
            const upperRests = new Map();
            const upperGraphics = new Map();
            for (const [staff, measure] of measures.entries()) {
                if (!measure) continue;
                for (const entry of measure.staffEntries) {
                    for (const voice of entry.graphicalVoiceEntries) {
                        for (const note of voice.notes) {
                            const beat = note.sourceNote.getAbsoluteTimestamp().RealValue * 4;
                            const voiceId = note.sourceNote.ParentVoiceEntry.ParentVoice.VoiceId;
                            const key = `${this.data.arrangement ? voiceId : 1}:${beat.toFixed(7)}`;
                            const element = note.getSVGGElement();
                            if (staff === 0 && element) upperGraphics.set(beat, element);
                            if (note.sourceNote.isRest()) {
                                if (this.data.arrangement && voiceId !== 1) continue;
                                if (staff === 0 && element) upperRests.set(key, element);
                                if (staff === 1 && upperRests.has(key)) {
                                    const source = upperRests.get(key);
                                    const copy = source.cloneNode(true);
                                    copy.removeAttribute('id');
                                    copy.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
                                    const box = source.getBBox();
                                    copy.setAttribute('transform', `translate(0 ${measure.stave.getYForLine(2.5) - box.y - box.height / 2})`);
                                    copy.classList.add('tab-rest-copy');
                                    source.ownerSVGElement.appendChild(copy);
                                }
                                continue;
                            }
                            const mapped = this.byTime.get(key);
                            if (!mapped) continue;
                            const svg = element?.ownerSVGElement || upperGraphics.get(beat)?.ownerSVGElement;
                            if (!svg) continue;
                            let box;
                            if (staff === 0 && element) box = element.getBBox();
                            else {
                                const vf = note.vfnote[0];
                                box = {x: vf.getAbsoluteX() - 4, y: vf.getYs()[0] - 12, width: Math.max(vf.getWidth(), 16) + 8, height: 24};
                            }
                            const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                            for (const [key, value] of Object.entries({x: box.x - 3, y: box.y - 3, width: box.width + 6, height: box.height + 6,
                                rx: 4, tabindex: 0, role: 'button', 'data-tab-note': mapped.note_id, 'data-start': mapped.start, 'data-staff': staff,
                                'data-role': mapped.role || 'melody',
                                'aria-label': `${({melody: 'メロディー', bass: 'ベース', accompaniment: '伴奏'})[mapped.role || 'melody']}・開始${mapped.start}の${staff === 1 ? 'TAB' : '五線譜'}音符を選択${mapped.missing ? '（未変換）' : ''}`,
                                'aria-pressed': String(mapped.note_id === this.selected)})) rect.setAttribute(key, value);
                            rect.classList.add('tab-hit');
                            rect.classList.toggle('tab-selected', mapped.note_id === this.selected);
                            rect.classList.toggle('tab-missing', mapped.missing);
                            rect.addEventListener('click', () => this.select(mapped.note_id));
                            rect.addEventListener('keydown', event => {
                                if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); this.select(mapped.note_id); }
                            });
                            svg.appendChild(rect);
                            if (staff === 1 && window.scoreEditor?.startDurationDrag) {
                                const handle = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                                handle.setAttribute('x', box.x + box.width - 3); handle.setAttribute('y', box.y - 3);
                                handle.setAttribute('width', '8'); handle.setAttribute('height', box.height + 6);
                                handle.setAttribute('rx', '3'); handle.classList.add('tab-duration-handle');
                                handle.setAttribute('aria-label', '音価をドラッグして変更');
                                handle.setAttribute('tabindex', '0');
                                handle.addEventListener('pointerdown', event => window.scoreEditor.startDurationDrag(event, mapped.note_id));
                                svg.appendChild(handle);
                            }
                            if (staff === 1) {
                                const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                                label.setAttribute('x', note.vfnote[0].getAbsoluteX());
                                label.setAttribute('y', measure.stave.getYForLine(5) + 56 + ((mapped.voice || 1) - 1) * 13);
                                label.setAttribute('fill', ({bass: '#1565C0', accompaniment: '#8E247A'})[mapped.role] || '#222222');
                                label.setAttribute('text-anchor', 'middle');
                                label.setAttribute('font-size', '10');
                                label.classList.add('tab-rhythm');
                                label.textContent = ({whole: '全', half: '2分', quarter: '4分', eighth: '8分', '16th': '16分', '32nd': '32分', '64th': '64分'}[mapped.type] || mapped.type) + '·'.repeat(mapped.dots);
                                svg.appendChild(label);
                            }
                        }
                    }
                }
            }
        }
    }
}

// The inspector exposes every server-validated position. These quick buttons
// only update the form selection; the existing submit action remains the
// explicit commit step, so an accidental click does not change the score.
document.querySelectorAll('[data-fingering-position]').forEach(button => {
    button.addEventListener('click', () => {
        const select = document.getElementById('tab-position');
        if (!select) return;
        select.value = button.dataset.fingeringPosition;
        document.querySelectorAll('[data-fingering-position]').forEach(item =>
            item.classList.toggle('selected', item.dataset.fingeringPosition === select.value));
        select.focus();
    });
});
