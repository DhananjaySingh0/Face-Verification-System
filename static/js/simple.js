/* Register + Verify pages (data-mode="register" | "match"). Strict CSP: no inline scripts, no inline styles. */
(function () {
  'use strict';
  var app = document.getElementById('app');
  var mode = app.dataset.mode, url = app.dataset.url;
  var $ = function (id) { return document.getElementById(id); };
  var el = FaceUI.el;
  var busy = $('busy'), result = $('result'), idle = $('idle'), go = $('btn-go'), box = $('camera-box');
  var cam = new FaceCamera({ video: $('video'), canvas: $('canvas') });
  var current = null, extras = [], facing = 'user', cameraOn = false, body = null;

  var NS = 'http://www.w3.org/2000/svg';
  function icon(name) {
    var s = document.createElementNS(NS, 'svg'), u = document.createElementNS(NS, 'use');
    s.setAttribute('class', 'ico'); s.setAttribute('aria-hidden', 'true');
    u.setAttribute('href', '#i-' + name); s.appendChild(u);
    return s;
  }
  function say(m) { busy.textContent = m || ''; }
  function startLabel(t) { $('start-label').textContent = t; }
  function camState(s) {   // 'off' | 'live' | 'photo'
    box.classList.toggle('is-live', s === 'live');
    box.classList.toggle('has-photo', s === 'photo');
    if (s !== 'photo') box.classList.remove('is-scanning');
  }

  // Phone box: "+<country code> <number>"; India (+91) is limited to 10 digits, others to 12.
  var CODES = ['977', '880', '971', '91', '94', '92', '44', '61', '1'];
  function fixPhone() {
    var f = $('phone');
    if (!f) return;
    var d = f.value.replace(/\D/g, '');
    var cc = '';
    for (var i = 0; i < CODES.length; i++) { if (d.indexOf(CODES[i]) === 0) { cc = CODES[i]; break; } }
    if (!cc) { f.value = d ? '+' + d.slice(0, 3) : '+'; return; }
    var rest = d.slice(cc.length).slice(0, cc === '91' ? 10 : 12);
    f.value = '+' + cc + (rest || f.value.slice(-1) === ' ' ? ' ' : '') + rest;
  }
  function parsePhone() {
    var phone = ($('phone').value || '').trim(), all = phone.replace(/\D/g, '');
    var m = /^(91|977|880|94|92|971|1|44|61)(\d{6,12})$/.exec(all);
    if (!phone.startsWith('+') || !m) return { error: 'Type the number with country code, e.g. +91 9876543210.' };
    if (m[1] === '91' && !/^[6-9]\d{9}$/.test(m[2])) return { error: 'Type a real 10-digit mobile number after +91.' };
    return { value: '+' + m[1] + m[2] };
  }

  // Registration steps: 1 details -> 2 photo -> 3 save
  function refreshSteps() {
    if (mode !== 'register') return;
    var s1 = $('name').value.trim().length >= 2 && !parsePhone().error, s2 = !!current;
    function set(id, state) { var n = $(id); n.classList.toggle('is-active', state === 'active'); n.classList.toggle('is-done', state === 'done'); }
    set('step1', s1 ? 'done' : 'active');
    set('step2', s2 ? 'done' : (s1 ? 'active' : ''));
    set('step3', s1 && s2 ? 'active' : '');
    $('step-pill').textContent = 'Step ' + (s1 ? (s2 ? 3 : 2) : 1) + ' of 3';
  }
  if ($('phone')) $('phone').addEventListener('input', function () { fixPhone(); refreshSteps(); });
  if ($('name')) $('name').addEventListener('input', refreshSteps);

  function setPhoto(blob) {
    current = blob;
    $('preview').src = URL.createObjectURL(blob);
    camState('photo');
    refreshSteps();
  }

  $('btn-start').addEventListener('click', async function () {
    try {
      if (cameraOn) {                       // second press = take the photo (a short burst of 3 frames)
        var startBtn = $('btn-start'), first, more = [];
        startBtn.disabled = true; $('btn-flip').hidden = true; go.disabled = true;
        say('Hold still...');
        try {
          first = await cam.capture();
          for (var n = 0; n < 2; n++) {
            await new Promise(function (ok) { setTimeout(ok, 350); });
            more.push(await cam.capture());
          }
        } finally { startBtn.disabled = false; go.disabled = false; }
        extras = more;
        setPhoto(first);
        cam.stop(); cameraOn = false;
        startLabel('Retake');
        say('');
        if (mode === 'match') send();       // verify page: check straight away
        return;
      }
      hideResult();
      cam.facing = facing;
      await cam.start();
      cameraOn = true;
      current = null; extras = []; refreshSteps();
      camState('live');
      $('btn-flip').hidden = false;
      startLabel('Capture Photo');
      say('');
    } catch (e) {
      cameraOn = false; camState('off');
      say(e.message + (window.isSecureContext ? '' : ' (This address is not secure: open the app as http://localhost:8000 on this PC, or use HTTPS on the phone.)'));
      busy.scrollIntoView({ block: 'center' });
    }
  });

  $('btn-flip').addEventListener('click', async function () {
    facing = facing === 'user' ? 'environment' : 'user';
    cam.facing = facing;
    try { await cam.start(); } catch (e) { say(e.message); }
  });

  // ------------------------------------------------------------ results
  function hideResult() {
    result.hidden = true; result.textContent = ''; body = null;
    if (idle) idle.hidden = false;
  }
  function showResult(kind, title, sub, o) {
    o = o || {};
    body = el('div', { class: 'res res-' + kind },
      el('div', { class: 'res-badge' }, icon(kind === 'ok' ? 'check' : kind === 'err' ? 'x' : 'alert')),
      el('h2', { text: title }));
    if (sub) body.appendChild(el('p', { class: 'res-sub', text: sub }));
    if (o.player) {
      var info = el('div', {}, el('strong', { text: o.player.name || ('ID ' + o.player.id) }),
                    el('span', { text: 'Player ID: ' + o.player.id }));
      if ('phone' in o.player) info.appendChild(el('span', { text: 'Phone: ' + (o.player.phone || '-') }));
      var card = el('div', { class: 'player-card' });
      var img = el('img', { src: '/photo-test/image/' + o.player.id + '?t=' + Date.now(), alt: 'Registered photo' });
      img.addEventListener('error', function () { img.remove(); });
      card.appendChild(img); card.appendChild(info); body.appendChild(card);
    }
    (o.notes || []).forEach(function (t) { body.appendChild(el('p', { class: 'res-note', text: t })); });
    result.textContent = '';
    result.appendChild(body);
    result.hidden = false;
    if (idle) idle.hidden = true;
    result.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  function action(label, iconName, cls, fn) {
    var b = el('button', { type: 'button', class: 'btn ' + cls }, icon(iconName), el('span', { text: label }));
    b.addEventListener('click', fn);
    return b;
  }
  function addActions() {
    var row = body.querySelector('.res-actions');
    if (!row) { row = el('div', { class: 'res-actions' }); body.appendChild(row); }
    for (var i = 0; i < arguments.length; i++) row.appendChild(arguments[i]);
  }
  function tryAgain() { hideResult(); current = null; extras = []; camState('off'); refreshSteps(); $('btn-start').click(); }
  function verifyAnother() {
    hideResult(); current = null; extras = []; camState('off'); startLabel('Open Camera'); say('');
    if ($('pid')) { $('pid').value = ''; $('details').hidden = true; $('details').textContent = ''; }
  }

  // Staff says "yes, same person": keep this photo's face data too, so the next check is easier
  function offerSave(pid) {
    var note = el('p', { class: 'res-note' });
    var btn = action('Yes, same person - save this photo', 'check', 'btn-gold', async function () {
      btn.disabled = true;
      var fd = new FormData();
      fd.append('image', current, 'photo.jpg');
      extras.forEach(function (b) { fd.append('extra', b, 'frame.jpg'); });
      var r = await FaceUI.request('/api/player/' + pid + '/add-photo', { method: 'POST', body: fd });
      note.textContent = r.data.message || 'Could not save.';
      if (r.data.ok) btn.hidden = true; else btn.disabled = false;
    });
    addActions(btn); body.appendChild(note);
  }

  async function send() {
    if (!current) { say('Take an image first.'); return; }
    var fd = new FormData();
    if (mode === 'register') {
      var name = $('name').value.trim();
      if (name.length < 2) { say('Type the player name first.'); return; }
      var ph = parsePhone();
      if (ph.error) { say(ph.error); return; }
      fd.append('name', name);
      fd.append('phone', ph.value);
    }
    if (mode === 'match' && $('pid').value.trim()) fd.append('player_id', $('pid').value.trim());
    fd.append('image', current, 'photo.jpg');
    extras.forEach(function (b) { fd.append('extra', b, 'frame.jpg'); });
    say(mode === 'match' ? 'Scanning the face... first time can take a few seconds.' : 'Saving... first time can take a few seconds.');
    go.disabled = true; box.classList.add('is-scanning');
    var r = await FaceUI.request(url, { method: 'POST', body: fd });
    go.disabled = false; box.classList.remove('is-scanning');
    say('');
    var d = r.data;
    if (!d.ok) {
      showResult('err', mode === 'match' ? 'Could not verify' : 'Could not register', d.message || 'Something went wrong.');
      addActions(action('Try Again', 'refresh', 'btn-primary', tryAgain));
      return;
    }
    if (mode === 'register') {
      showResult('ok', 'Player Registered', d.message, { notes: ['ID ' + d.player_id + ' can now be verified on the ground.'] });
      addActions(action('Register Another Player', 'user-plus', 'btn-primary', function () {
        hideResult(); $('name').value = ''; $('phone').value = '+91 '; current = null; extras = [];
        camState('off'); startLabel('Open Camera'); refreshSteps(); $('name').focus();
      }));
      $('name').value = ''; $('phone').value = '+91 '; current = null; extras = []; refreshSteps();
      return;
    }
    var score = 'Score ' + d.score + ' (needs ' + d.threshold + ' or more)';
    if (d.match) {
      showResult('ok', 'Match Found!', 'Player Verified Successfully', { player: { id: d.player_id, name: d.name, phone: d.phone }, notes: [score] });
      if (d.score < 0.75) offerSave(d.player_id);      // a weak match: worth keeping this photo as well
      addActions(action('Verify Another Player', 'shield-check', 'btn-primary', verifyAnother));
    } else if (d.other) {
      showResult('warn', 'Different Player', 'This face matches ' + d.other.name + ' (ID ' + d.other.player_id + '), not ID ' + d.checked_id + '.',
                 { player: { id: d.other.player_id, name: d.other.name, phone: d.other.phone }, notes: ['Score ' + d.other.score + ' (needs ' + d.threshold + ' or more)'] });
      addActions(action('Try Again', 'refresh', 'btn-primary', tryAgain));
    } else if (d.review) {
      showResult('warn', 'Close Match - Check Manually', 'Could be ' + d.candidate_name + ' (ID ' + d.candidate_id + '), but not sure.',
                 { player: { id: d.candidate_id, name: d.candidate_name }, notes: [score + '. Compare with the registered photo and ID proof.'] });
      offerSave(d.candidate_id);
      addActions(action('Try Again', 'refresh', 'btn-ghost', tryAgain));
    } else {
      showResult('err', 'No Match Found', 'Player verification failed.',
                 { notes: [d.checked_id ? 'This face does not match ID ' + d.checked_id + '.' : 'This player is not registered.', 'Closest ' + score.toLowerCase()] });
      addActions(action('Try Again', 'refresh', 'btn-primary', tryAgain));
    }
  }

  go.addEventListener('click', send);

  // Verify page: show name, phone and registered photo as soon as an ID is typed
  var pidBox = $('pid'), details = $('details'), lookupTimer = null;
  if (pidBox) {
    pidBox.addEventListener('input', function () {
      clearTimeout(lookupTimer);
      var id = pidBox.value.trim();
      details.hidden = true; details.textContent = '';
      if (!id) return;
      lookupTimer = setTimeout(async function () {
        var r = await FaceUI.request('/api/player/' + encodeURIComponent(id));
        if (pidBox.value.trim() !== id) return;          // user kept typing
        details.hidden = false; details.textContent = '';
        var d = r.data;
        if (!d.ok) { details.appendChild(el('p', { text: d.message || 'Not found.' })); return; }
        d.fields.forEach(function (f) {
          var label = f.key.replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); });
          details.appendChild(el('p', {}, el('strong', { text: label + ': ' }), f.value || '-'));
        });
        if (!d.registered_face) details.appendChild(el('p', { text: 'No face registered for this ID.' }));
        if (d.photo_url) details.appendChild(el('img', { src: d.photo_url + '?t=' + Date.now(), alt: 'Registered image', width: '140' }));
      }, 350);
    });
  }

  // opened from the All Players list: /player-verify?id=7
  var preId = new URLSearchParams(window.location.search).get('id');
  if (pidBox && preId && /^\d+$/.test(preId)) { pidBox.value = preId; pidBox.dispatchEvent(new Event('input')); }
  refreshSteps();
})();
