'use strict';
const $ = id => document.getElementById(id);
let filename = '', revision = 0, controller;
const token = document.querySelector('meta[name="aria-token"]').content;
function status(text) { $('status').textContent = text; }
function fail(text) { $('error').textContent = text; $('error').hidden = false; $('error').focus(); }
function resetResult() {
  revision++; controller?.abort(); $('result').value = ''; $('summary').textContent = '';
  $('copy').disabled = true; $('download').disabled = true; $('error').hidden = true;
  $('filter').disabled = false; $('results').setAttribute('aria-busy', 'false');
}
$('html').addEventListener('input', () => { filename = ''; resetResult(); status('Content changed. Filter again to update the result.'); });
$('file').addEventListener('change', async () => {
  resetResult(); const version = revision; const file = $('file').files[0]; if (!file) return;
  if (!/\.html?$/i.test(file.name) || file.size > 4 * 1024 * 1024) { fail('Choose an HTML file smaller than 4 MB.'); return; }
  try {
    const text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
    if (version !== revision) return;
    $('html').value = text; filename = file.name; status('File opened. Activate Filter content to continue.'); $('filter').focus();
  } catch { if (version === revision) fail('This file could not be read. Choose a UTF-8 HTML file.'); }
});
$('filter-form').addEventListener('submit', async event => {
  event.preventDefault(); resetResult(); const version = revision;
  if (!$('html').value.trim()) { fail('Open an HTML file or paste HTML first.'); return; }
  controller = new AbortController(); $('filter').disabled = true; $('results').setAttribute('aria-busy', 'true');
  status('Filtering content. The first request also loads the model.');
  try {
    const response = await fetch('/filter', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-ARIA-Token': token}, body: JSON.stringify({html: $('html').value, filename}), signal: controller.signal});
    const data = await response.json(); if (version !== revision) return;
    if (!response.ok) throw new Error(data.error || 'Filtering failed. Try again.');
    $('result').value = data.text;
    $('summary').textContent = `${data.removed} accessibility field or group${data.removed === 1 ? '' : 's'} removed. Review useful information before relying on this result.`;
    $('copy').disabled = !data.text; $('download').disabled = !data.text;
    status(`Filtering complete. ${data.removed} field or group${data.removed === 1 ? '' : 's'} removed.`); $('result').focus();
  } catch (error) { if (version === revision && error.name !== 'AbortError') { status('Filtering did not complete.'); fail(error.message); } }
  finally { if (version === revision) { $('filter').disabled = false; $('results').setAttribute('aria-busy', 'false'); } }
});
$('clear').addEventListener('click', () => { resetResult(); $('html').value = ''; $('file').value = ''; filename = ''; status('Content cleared. Ready for new content.'); $('html').focus(); });
$('copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('result').value); status('Filtered text copied.'); }
  catch { $('result').focus(); $('result').select(); status('Copy unavailable. Text selected; press Control+C to copy.'); }
});
$('download').addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([$('result').value], {type: 'text/plain;charset=utf-8'}));
  const link = document.createElement('a'); link.href = url; link.download = 'aria-filtered-text.txt'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000); status('Filtered text file saved to your browser download location.');
});
