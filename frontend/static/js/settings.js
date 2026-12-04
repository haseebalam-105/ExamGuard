let items = [];
async function load() {
  const d = await api('/api/settings'); items = d.settings;
  $('#rows').innerHTML = items.map(i => `<tr><td><label for="s_${i.key}" style="margin:0">${esc(i.label)}</label></td><td><input id="s_${i.key}" type="number" min="${i.min}" max="${i.max}" step="${i.step}" value="${i.value}"></td><td class="muted">${esc(i.unit)}</td><td class="muted">${esc(i.help)}${i.value != i.default ? ` <span class="badge">default ${i.default}</span>` : ''}</td></tr>`).join('');
}
$('#save').onclick = async () => { const p = {}; items.forEach(i => p[i.key] = $('#s_' + i.key).value); try { await api('/api/settings', {json: p}); toast('Settings saved'); load(); } catch (e) { toast(e.message, true); } };
$('#reset').onclick = async () => { if (!confirm('Restore all detection settings to their defaults?')) return; await api('/api/settings', {json: {reset: true}}); toast('Defaults restored'); load(); };
load().catch(e => toast(e.message, true));
