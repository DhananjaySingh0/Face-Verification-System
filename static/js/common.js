/* Shared helpers. No inline scripts are used anywhere (strict CSP). */
(function () {
  'use strict';

  function csrf() {
    var m = document.querySelector('meta[name="csrf"]');
    return m ? m.content : '';
  }

  /** el('div', {class:'x', text:'hi'}, child1, child2) - builds DOM safely (no innerHTML). */
  function el(tag, props) {
    var node = document.createElement(tag);
    props = props || {};
    Object.keys(props).forEach(function (k) {
      if (k === 'text') node.textContent = props[k];
      else if (k === 'class') node.className = props[k];
      else if (k === 'on') Object.keys(props.on).forEach(function (ev) { node.addEventListener(ev, props.on[ev]); });
      else node.setAttribute(k, props[k]);
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c == null) continue;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    }
    return node;
  }

  /** fetch wrapper that always sends the CSRF token and always resolves to {status, data}. */
  async function request(url, opts) {
    opts = opts || {};
    var headers = { 'X-CSRF-Token': csrf(), 'Accept': 'application/json' };
    var res;
    try {
      res = await fetch(url, {
        method: opts.method || 'GET',
        body: opts.body || undefined,
        headers: headers,
        credentials: 'same-origin'
      });
    } catch (e) {
      return { status: 0, data: { ok: false, error: 'network', message: 'Network error. Check your connection.' } };
    }
    var data;
    try { data = await res.json(); }
    catch (e) { data = { ok: false, error: 'bad_response', message: 'Unexpected server response (' + res.status + ').' }; }
    return { status: res.status, data: data };
  }

  window.FaceUI = { csrf: csrf, el: el, request: request };
})();
