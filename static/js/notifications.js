/* LabMS notifications — polling feed, toast popups, OS notifications,
   Web Push subscription. Loaded on every authenticated page (base.html). */
(function () {
  'use strict';

  var POLL_MS = 20000;
  var LS_LAST_ID = 'labms_notif_last_id';
  var LS_ASKED = 'labms_notif_perm_asked';
  var state = { unread: 0, items: [], maxId: 0 };

  function $(sel) { return document.querySelector(sel); }

  function csrfHeaders() {
    var t = window.LABMS_CSRF_TOKEN ||
      (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
    return { 'Content-Type': 'application/json', 'X-CSRFToken': t };
  }

  // ---------- Notification chime (Web Audio, no asset needed) ----------
  var audioCtx = null;
  function playChime() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx) audioCtx = new Ctx();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      var t = audioCtx.currentTime;
      [880, 1174.66].forEach(function (freq, i) {
        var osc = audioCtx.createOscillator();
        var gain = audioCtx.createGain();
        osc.type = 'sine';
        osc.frequency.value = freq;
        var start = t + i * 0.18;
        gain.gain.setValueAtTime(0.0001, start);
        gain.gain.exponentialRampToValueAtTime(0.25, start + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.35);
        osc.connect(gain).connect(audioCtx.destination);
        osc.start(start);
        osc.stop(start + 0.4);
      });
    } catch (e) { /* audio unavailable — stay silent */ }
  }

  function toast(title, body, kind, link) {
    playChime();
    if (window.LabMS && window.LabMS.showToast) {
      window.LabMS.showToast((title ? title + ' — ' : '') + (body || ''),
                             kind === 'approval_pending' ? 'warning' : 'info');
    }
  }

  function osNotify(title, body, link) {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    try {
      var n = new Notification(title, { body: body || '', icon: '/static/images/icon-192.png' });
      n.onclick = function () {
        window.focus();
        if (link) window.location.href = link;
        n.close();
      };
    } catch (e) { /* ignore */ }
  }

  function maybeAskPermission() {
    if (!('Notification' in window)) return;
    if (Notification.permission === 'default' && !localStorage.getItem(LS_ASKED)) {
      // Ask once, on first interaction with the page.
      var ask = function () {
        localStorage.setItem(LS_ASKED, '1');
        Notification.requestPermission().catch(function () {});
        document.removeEventListener('click', ask, true);
        document.removeEventListener('keydown', ask, true);
      };
      document.addEventListener('click', ask, true);
      document.addEventListener('keydown', ask, true);
    }
  }

  // ---------- Push subscription ----------
  function urlBase64ToUint8Array(base64String) {
    var padding = '='.repeat((4 - base64String.length % 4) % 4);
    var base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    var raw = atob(base64);
    var arr = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
    return arr;
  }

  function subscribePush() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window) ||
        !('Notification' in window)) return;
    navigator.serviceWorker.ready.then(function (reg) {
      return fetch('/api/push/vapid-key').then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d.key) return null;
          return reg.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: urlBase64ToUint8Array(d.key)
          });
        });
    }).then(function (sub) {
      if (!sub) return;
      return fetch('/api/push/subscribe', {
        method: 'POST', headers: csrfHeaders(), body: JSON.stringify(sub)
      });
    }).catch(function () { /* push is best-effort */ });
  }

  // ---------- Bell dropdown ----------
  function renderBell() {
    var badge = $('#notifBadge');
    var menu = $('#notifMenu');
    if (!badge || !menu) return;

    badge.textContent = state.unread > 99 ? '99+' : state.unread;
    badge.classList.toggle('d-none', state.unread === 0);

    if (!state.items.length) {
      menu.innerHTML = '<li class="text-center text-muted small py-3">' +
        '<i class="bi bi-bell-slash"></i> No notifications</li>';
      return;
    }

    var html = '';
    state.items.slice(0, 10).forEach(function (n) {
      var icon = n.kind === 'approval_pending' ? 'bi-exclamation-circle-fill text-warning'
               : n.kind === 'report_approved' ? 'bi-check-circle-fill text-success'
               : n.kind === 'sent_back' ? 'bi-arrow-counterclockwise text-danger'
               : 'bi-bell-fill text-primary';
      html += '<li><a class="dropdown-item notif-item py-2" href="' +
        (n.link || '#') + '" data-id="' + n.id + '"' +
        (n.is_read ? '' : ' style="background:rgba(13,110,253,0.06);"') + '>' +
        '<div class="d-flex gap-2 align-items-start">' +
        '<i class="bi ' + icon + ' mt-1"></i>' +
        '<div class="flex-grow-1">' +
        '<div class="fw-semibold" style="font-size:0.82rem;">' + esc(n.title) + '</div>' +
        '<div class="text-muted" style="font-size:0.75rem;">' + esc(n.message || '') + '</div>' +
        '<div class="text-muted" style="font-size:0.68rem;">' + esc(n.created_at) + '</div>' +
        '</div></div></a></li>';
    });
    html += '<li><hr class="dropdown-divider my-1"></li>' +
      '<li><button class="dropdown-item text-center small" id="notifReadAll">' +
      '<i class="bi bi-check2-all"></i> Mark all as read</button></li>';
    menu.innerHTML = html;

    menu.querySelectorAll('.notif-item').forEach(function (a) {
      a.addEventListener('click', function () {
        var id = a.getAttribute('data-id');
        fetch('/api/notifications/' + id + '/read', { method: 'POST', headers: csrfHeaders() });
      });
    });
    var ra = $('#notifReadAll');
    if (ra) ra.addEventListener('click', function () {
      fetch('/api/notifications/read-all', { method: 'POST', headers: csrfHeaders() })
        .then(poll);
    });
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // ---------- Polling ----------
  function poll() {
    fetch('/api/notifications')
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var prevMax = state.maxId;
        state.unread = d.unread || 0;
        state.items = d.items || [];
        state.maxId = state.items.length ? state.items[0].id : 0;
        renderBell();

        var lastSeen = parseInt(localStorage.getItem(LS_LAST_ID) || '0', 10);
        // First ever load: just record, don't spam toasts.
        if (!localStorage.getItem(LS_LAST_ID)) {
          localStorage.setItem(LS_LAST_ID, String(state.maxId));
          return;
        }
        var fresh = state.items.filter(function (n) {
          return n.id > lastSeen;
        });
        if (fresh.length) {
          localStorage.setItem(LS_LAST_ID, String(state.maxId));
          fresh.slice().reverse().forEach(function (n) {
            toast(n.title, n.message, n.kind, n.link);
            osNotify(n.title, n.message, n.link);
          });
        }
      })
      .catch(function () { /* offline — retry next tick */ });
  }

  // ---------- Boot ----------
  function init() {
    maybeAskPermission();
    // Browsers block audio until the user interacts — unlock on first gesture.
    var unlock = function () {
      try {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        if (Ctx && !audioCtx) audioCtx = new Ctx();
        if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
      } catch (e) {}
      document.removeEventListener('click', unlock, true);
      document.removeEventListener('keydown', unlock, true);
    };
    document.addEventListener('click', unlock, true);
    document.addEventListener('keydown', unlock, true);
    poll();
    setInterval(poll, POLL_MS);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) poll();
    });
    subscribePush();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
