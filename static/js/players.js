(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var tbody = $('ptbody'), all = [];

  function draw() {
    var q = ($('psearch').value || '').trim().toLowerCase(), el = FaceUI.el;
    var rows = all.filter(function (p) {
      return !q || p.name.toLowerCase().indexOf(q) >= 0 || String(p.id).indexOf(q) === 0 || p.phone.indexOf(q) >= 0;
    });
    $('pcount').textContent = '(' + all.length + ' total)';
    tbody.textContent = '';
    if (!rows.length) {
      tbody.appendChild(el('tr', {}, el('td', { colspan: '4', class: 'muted', text: all.length ? 'No match.' : 'Nobody registered yet.' })));
      return;
    }
    rows.forEach(function (p) {
      var pic = p.photo ? el('img', { src: '/photo-test/image/' + p.id, alt: '', loading: 'lazy', class: 'thumb' })
                        : el('span', { class: 'noimg', text: p.name.charAt(0).toUpperCase() });
      pic.style.cursor = 'pointer';
      pic.addEventListener('click', function () { openDetails(p.id); });
      var name = el('button', { type: 'button', class: 'namelink', title: 'Click to see details', text: p.name });
      name.addEventListener('click', function () { openDetails(p.id); });
      var tr = el('tr', {}, el('td', {}, name), el('td', {}, pic), el('td', { text: String(p.id) }), el('td', { text: p.phone || '-' }));
      tbody.appendChild(tr);
    });
  }

  var dlg = $('pdialog');
  var current = null;
  async function openDetails(id) {
    var el = FaceUI.el, box = $('pdetails');
    $('pconfirm').hidden = true; $('pdelete').hidden = false;
    box.textContent = 'Loading...';
    dlg.showModal();
    var r = await FaceUI.request('/api/player/' + id), d = r.data;
    box.textContent = '';
    if (!d.ok) { box.appendChild(el('p', { text: d.message || 'Could not load.' })); return; }
    if (d.photo_url) box.appendChild(el('img', { src: d.photo_url + '?t=' + Date.now(), alt: 'Player image', class: 'bigphoto' }));
    d.fields.forEach(function (f) {
      var label = f.key.replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); });
      box.appendChild(el('p', {}, el('strong', { text: label + ': ' }), f.value || '-'));
    });
    if (!d.registered_face) box.appendChild(el('p', { class: 'muted', text: 'No face registered for this player.' }));
    var nm = d.fields.filter(function (f) { return f.key === 'name'; })[0];
    current = { id: id, name: nm ? nm.value : 'ID ' + id };
  }
  $('pclose').addEventListener('click', function () { dlg.close(); });
  function askDelete(show) {
    $('pconfirm').hidden = !show;
    $('pdelete').hidden = show;
    if (show) $('pconfirm-text').textContent = 'Are you sure you want to delete ' + current.name + ' (ID ' + current.id + ')? Their face data and image will be removed. This cannot be undone.';
  }
  $('pdelete').addEventListener('click', function () { if (current) askDelete(true); });
  $('pno').addEventListener('click', function () { askDelete(false); });
  $('pyes').addEventListener('click', async function () {
    if (!current) return;
    $('pyes').disabled = true;
    var r = await FaceUI.request('/api/player/' + current.id + '/delete', { method: 'POST' });
    $('pyes').disabled = false;
    if (!r.data.ok) { $('pconfirm-text').textContent = r.data.message || 'Could not delete.'; return; }
    askDelete(false);
    dlg.close();
    current = null;
    load();
  });
  dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });   // click outside closes

  $('psearch').addEventListener('input', draw);
  function load() { return FaceUI.request('/api/players').then(function (r) { all = r.data.ok ? r.data.players : []; draw(); }); }
  load();
})();
