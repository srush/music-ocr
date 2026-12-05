/* Local-only editor: no network calls; the original MusicXML remains intact. */
const data = JSON.parse(document.getElementById('score-data').textContent);
const storageKey = `musicocr-fingers-${data.source_sha256}`;
let edits = {};
try { edits = JSON.parse(localStorage.getItem(storageKey) || '{}'); } catch (_) {}
const status = document.getElementById('status');
function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(edits)); } catch (_) {}
  status.textContent = `${Object.keys(edits).length} notes edited`;
}
for (const row of data.rows) {
  const tr = document.createElement('tr');
  tr.dataset.measure = row.measure;
  for (const text of [`${row.part} / ${row.printed_measure}`, `${row.staff} / ${row.voice}`, row.pitch]) {
    const td = document.createElement('td'); td.textContent = text; tr.append(td);
  }
  for (const field of ['finger', 'reminder']) {
    const td = document.createElement('td'), input = document.createElement('input');
    input.setAttribute('aria-label', `${row.id} ${row.pitch} ${field}`);
    input.value = edits[row.id]?.[field] ?? row[field];
    input.maxLength = field === 'finger' ? 16 : 160;
    input.style.width = field === 'finger' ? '6em' : '95%';
    if (field === 'finger') input.pattern = '[1-5](\\s*[-/]\\s*[1-5])*';
    input.addEventListener('input', () => {
      const value = input.value.trim();
      edits[row.id] ??= {id: row.id};
      if (value === row[field]) delete edits[row.id][field];
      else edits[row.id][field] = value;
      if (Object.keys(edits[row.id]).length === 1) delete edits[row.id];
      save();
    });
    td.append(input); tr.append(td);
  }
  document.getElementById('notes').append(tr);
}
document.getElementById('measure-filter').addEventListener('input', e => {
  for (const row of document.querySelectorAll('#notes tr')) row.hidden = !!e.target.value && row.dataset.measure !== e.target.value;
});
function valid() {
  for (const input of document.querySelectorAll('#notes input')) {
    if (!input.checkValidity()) { input.closest('tr').hidden = false; input.reportValidity(); return false; }
  }
  return true;
}
function download(name, value, type) {
  const url = URL.createObjectURL(new Blob([value], {type}));
  const a = document.createElement('a'); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
document.getElementById('download-json').onclick = () => {
  if (valid()) download(`${data.filename}.annotations.json`, JSON.stringify({version:1, source_sha256:data.source_sha256, edits:Object.values(edits)}, null, 2), 'application/json');
};
function child(parent, tag) {
  let result = Array.from(parent.children).find(e => e.tagName === tag);
  if (!result) { result = parent.ownerDocument.createElement(tag); parent.append(result); }
  return result;
}
document.getElementById('download-xml').onclick = () => {
  if (!valid()) return;
  const doc = new DOMParser().parseFromString(data.xml, 'application/xml');
  Array.from(doc.documentElement.children).filter(e => e.tagName === 'part').forEach((part, pi) => {
    Array.from(part.children).filter(e => e.tagName === 'measure').forEach((measure, mi) => {
      Array.from(measure.children).filter(e => e.tagName === 'note').forEach((note, ni) => {
        const edit = edits[`p${pi+1}-m${mi+1}-n${ni+1}`]; if (!edit) return;
        if ('finger' in edit) {
          note.querySelectorAll('notations > technical > fingering').forEach(e => e.remove());
          if (edit.finger) {
            const notations = child(note, 'notations');
            const later = Array.from(note.children).find(e => ['lyric','play','listen'].includes(e.tagName));
            if (later) note.insertBefore(notations, later);
            const fingering = child(child(notations, 'technical'), 'fingering');
            fingering.textContent = edit.finger;
            fingering.setAttribute('placement', note.querySelector('staff')?.textContent === '2' ? 'below' : 'above');
          }
        }
        if ('reminder' in edit) {
          note.querySelectorAll('lyric[name="musicocr-hand-reminder"]').forEach(e => e.remove());
          if (edit.reminder) {
            const lyric = doc.createElement('lyric'); lyric.setAttribute('name','musicocr-hand-reminder'); lyric.setAttribute('number','99');
            child(lyric,'syllabic').textContent = 'single'; child(lyric,'text').textContent = edit.reminder;
            const later = Array.from(note.children).find(e => ['play','listen'].includes(e.tagName));
            note.insertBefore(lyric, later || null);
          }
        }
      });
    });
  });
  download(`${data.filename}.fingered.musicxml`, new XMLSerializer().serializeToString(doc), 'application/vnd.recordare.musicxml+xml');
};
save();
