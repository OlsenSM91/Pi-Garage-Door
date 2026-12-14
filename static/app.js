/* Garage Control front-end. Plain JS, no build step. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const body = document.body;

  // ---------- shared ----------
  let toastTimer;
  function showToast(msg, type) {
    const el = $('toast');
    if (!el) return;
    clearTimeout(toastTimer);
    el.textContent = msg;
    el.className = 'toast visible ' + type;
    toastTimer = setTimeout(() => { el.className = 'toast ' + type; }, 3500);
  }
  window.gdToast = showToast;

  // ---------- WebAuthn helpers ----------
  const b64uToBuf = (s) => {
    const pad = '='.repeat((4 - (s.length % 4)) % 4);
    const bin = atob((s + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(bin, (c) => c.charCodeAt(0)).buffer;
  };
  const bufToB64u = (buf) => {
    const bytes = new Uint8Array(buf);
    let bin = '';
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  };
  const passkeysUsable = () =>
    window.isSecureContext && !!window.PublicKeyCredential && location.hostname === body.dataset.rpId;

  async function postJSON(url, data, headers) {
    const r = await fetch(url, {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, headers || {}),
      body: data === undefined ? undefined : JSON.stringify(data),
      credentials: 'same-origin',
    });
    let payload = {};
    try { payload = await r.json(); } catch (_) {}
    if (!r.ok) throw new Error(payload.detail || ('Request failed (' + r.status + ')'));
    return payload;
  }

  function credentialToJSON(cred) {
    const resp = cred.response;
    const out = {
      id: cred.id,
      rawId: bufToB64u(cred.rawId),
      type: cred.type,
      clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
      authenticatorAttachment: cred.authenticatorAttachment || undefined,
      response: { clientDataJSON: bufToB64u(resp.clientDataJSON) },
    };
    if (resp.attestationObject) {
      out.response.attestationObject = bufToB64u(resp.attestationObject);
      out.response.transports = resp.getTransports ? resp.getTransports() : [];
    } else {
      out.response.authenticatorData = bufToB64u(resp.authenticatorData);
      out.response.signature = bufToB64u(resp.signature);
      out.response.userHandle = resp.userHandle ? bufToB64u(resp.userHandle) : null;
    }
    return out;
  }

  // Sign in. mediation 'conditional' = passkey suggestions in the username autofill.
  let pendingSignIn = null;
  async function signInWithPasskey(conditional) {
    if (pendingSignIn) pendingSignIn.abort();
    const ctrl = new AbortController();
    pendingSignIn = ctrl;
    const opts = await postJSON('/webauthn/login/begin');
    const publicKey = {
      challenge: b64uToBuf(opts.challenge),
      rpId: opts.rpId,
      timeout: opts.timeout,
      userVerification: opts.userVerification,
      allowCredentials: [],
    };
    const cred = await navigator.credentials.get({
      publicKey, signal: ctrl.signal, mediation: conditional ? 'conditional' : 'optional',
    });
    const res = await postJSON('/webauthn/login/finish', credentialToJSON(cred));
    location.href = res.redirect || '/';
  }

  async function registerPasskey(label) {
    const csrf = body.dataset.csrf;
    const opts = await postJSON('/webauthn/register/begin', undefined, { 'X-CSRF-Token': csrf });
    const publicKey = {
      challenge: b64uToBuf(opts.challenge),
      rp: opts.rp,
      user: { id: b64uToBuf(opts.user.id), name: opts.user.name, displayName: opts.user.displayName },
      pubKeyCredParams: opts.pubKeyCredParams,
      timeout: opts.timeout,
      attestation: opts.attestation,
      authenticatorSelection: opts.authenticatorSelection,
      excludeCredentials: (opts.excludeCredentials || []).map((c) => ({ type: c.type, id: b64uToBuf(c.id), transports: c.transports })),
    };
    const cred = await navigator.credentials.create({ publicKey });
    await postJSON('/webauthn/register/finish', { credential: credentialToJSON(cred), label: label || '' }, { 'X-CSRF-Token': csrf });
  }
  window.gdRegisterPasskey = registerPasskey;

  const friendlyError = (e) => {
    if (e && (e.name === 'NotAllowedError' || e.name === 'AbortError')) return null; // user cancelled
    if (e && e.name === 'InvalidStateError') return 'This device already has a passkey for this account.';
    return (e && e.message) || 'Something went wrong';
  };

  // ---------- login page ----------
  if (body.classList.contains('page-login') && passkeysUsable()) {
    const pkSection = $('pkSection');
    const pwForm = $('pwForm');
    const showPassword = body.dataset.showPassword === '1';
    pkSection.hidden = false;
    if (!showPassword) pwForm.hidden = true;
    else $('pwReveal').hidden = true;

    const startAutofill = async () => {
      if (!(PublicKeyCredential.isConditionalMediationAvailable && await PublicKeyCredential.isConditionalMediationAvailable())) return;
      signInWithPasskey(true).catch((e) => {
        const msg = friendlyError(e);
        if (msg) showLoginError(msg);
      });
    };
    $('pwReveal').addEventListener('click', () => {
      pwForm.hidden = false;
      $('pwReveal').hidden = true;
      $('username').focus();
      startAutofill();
    });
    if (showPassword) startAutofill();

    $('pkBtn').addEventListener('click', async () => {
      const btn = $('pkBtn');
      btn.disabled = true;
      try {
        await signInWithPasskey(false);
      } catch (e) {
        const msg = friendlyError(e);
        if (msg) showLoginError(msg);
        btn.disabled = false;
      }
    });
  }

  function showLoginError(msg) {
    let el = document.querySelector('.card .error');
    if (!el) {
      el = document.createElement('div');
      el.className = 'error';
      el.setAttribute('role', 'alert');
      $('pkSection').before(el);
    }
    el.textContent = msg;
  }

  // ---------- "Trust this phone?" banner ----------
  const enrollBanner = $('enrollBanner');
  if (enrollBanner) {
    const cleanUrl = () => history.replaceState(null, '', '/');
    if (!passkeysUsable()) { enrollBanner.hidden = true; cleanUrl(); }
    $('enrollDismiss').addEventListener('click', () => { enrollBanner.hidden = true; cleanUrl(); });
    $('enrollBtn').addEventListener('click', async () => {
      const btn = $('enrollBtn');
      btn.disabled = true;
      try {
        await registerPasskey('');
        enrollBanner.hidden = true;
        cleanUrl();
        showToast('Passkey added — this phone is trusted', 'ok');
      } catch (e) {
        const msg = friendlyError(e);
        if (msg) showToast(msg, 'err');
        btn.disabled = false;
      }
    });
  }

  const pwBtn = $('pwBtn');
  if (pwBtn) {
    pwBtn.addEventListener('click', () => {
      const input = $('password');
      const vis = input.type === 'text';
      input.type = vis ? 'password' : 'text';
      $('iconShow').style.display = vis ? '' : 'none';
      $('iconHide').style.display = vis ? 'none' : '';
      pwBtn.setAttribute('aria-label', vis ? 'Show password' : 'Hide password');
    });
  }

  // ---------- control page ----------
  if (body.classList.contains('page-control')) {
    const tForm = $('tForm');
    const tBtn = $('tBtn');
    const SVG_SPIN = '<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#3f5247" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>';
    const BAD_FEELING_MINUTES = 15; // same threshold as the Discord "left open" alert
    let btnLabel = '[ activate ]';

    function setState(cls, badge, title, hint, label) {
      $('sCard').className = 'status-card ' + cls;
      $('sIcon').innerHTML = cls === 'state-loading' ? SVG_SPIN : '';
      $('sBadge').textContent = badge;
      $('sTitle').textContent = title;
      $('sHint').textContent = hint;
      btnLabel = label || '[ activate ]';
      if (!tBtn.disabled) tBtn.innerHTML = '<span>' + btnLabel + '</span>';
    }
    const clock = () => new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' });
    function openHint(minutes) {
      if (minutes == null) return 'door is open';
      if (minutes >= BAD_FEELING_MINUTES) return 'I have a bad feeling about this\u2026';
      return 'open ' + (minutes < 1 ? '< 1 min' : minutes + ' min');
    }

    async function updateStatus() {
      try {
        const r = await fetch('/status', { cache: 'no-store' });
        if (r.status === 401) { location.href = '/login'; return; }
        if (!r.ok) { setState('state-loading', 'unavailable', 'ERR', 'could not read sensor'); return; }
        const d = await r.json();
        if (window.gdCameraCheck) window.gdCameraCheck(d.camera_running);
        if (d.is_open) setState('state-open', 'warning', 'OPEN', openHint(d.open_minutes), '[ close ]');
        else setState('state-closed', 'secured', 'CLOSED', 'sensor ok \u00b7 ' + clock(), '[ open ]');
      } catch (e) {
        setState('state-loading', 'offline', 'NO LINK', 'check your network');
      }
    }
    updateStatus();
    setInterval(() => { if (document.visibilityState === 'visible') updateStatus(); }, 3000);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') updateStatus(); });

    tForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      tBtn.disabled = true;
      tBtn.innerHTML = '<span>[ &hellip; ]</span>';
      try {
        const r = await fetch('/trigger', { method: 'POST', body: new FormData(tForm) });
        if (r.status === 401) { location.href = '/login'; return; }
        if (r.ok) { showToast('door activated', 'ok'); setTimeout(updateStatus, 600); }
        else {
          let msg = 'Failed to trigger';
          try { msg = (await r.json()).detail || msg; } catch (_) {}
          showToast(msg, 'err');
        }
      } catch (err) {
        showToast('Connection error', 'err');
      } finally {
        setTimeout(() => { tBtn.disabled = false; tBtn.innerHTML = '<span>' + btnLabel + '</span>'; }, 2000);
      }
    });
  }
})();

/* ---------- settings page ---------- */
(function () {
  'use strict';
  if (!document.body.classList.contains('page-settings')) return;
  document.querySelectorAll('form.js-confirm').forEach((f) => {
    f.addEventListener('submit', (e) => { if (!confirm(f.dataset.confirm)) e.preventDefault(); });
  });
  document.querySelectorAll('.js-rename').forEach((btn) => {
    btn.addEventListener('click', () => {
      const form = btn.closest('.item').querySelector('form.rename');
      form.hidden = !form.hidden;
      if (!form.hidden) form.querySelector('input[name=label]').focus();
    });
  });
  const add = document.getElementById('addPasskey');
  if (add) {
    add.addEventListener('click', async () => {
      add.disabled = true;
      try {
        await window.gdRegisterPasskey('');
        location.reload();
      } catch (e) {
        const cancelled = e && (e.name === 'NotAllowedError' || e.name === 'AbortError');
        if (!cancelled) {
          const msg = e && e.name === 'InvalidStateError'
            ? 'This device already has a passkey for this account.'
            : ((e && e.message) || 'Could not add passkey');
          window.gdToast(msg, 'err');
        }
        add.disabled = false;
      }
    });
  }
})();

/* ---------- camera panel ---------- */
(function () {
  'use strict';
  const panel = document.getElementById('camPanel');
  if (!panel) return;
  const img = document.getElementById('camImg');
  const msg = document.getElementById('camMsg');
  let retryTimer = null;

  function setMsg(text) {
    msg.textContent = text;
    msg.hidden = !text;
  }

  function start() {
    clearTimeout(retryTimer);
    setMsg(img.hidden ? 'connecting to camera…' : '');
    img.src = '/camera/stream?t=' + Date.now();
  }

  function stop() {
    clearTimeout(retryTimer);
    // Dropping the src closes the HTTP connection so the Pi stops streaming.
    img.removeAttribute('src');
  }

  img.addEventListener('load', () => { img.hidden = false; setMsg(''); });
  img.addEventListener('error', () => {
    if (!img.getAttribute('src')) return;
    img.hidden = true;
    setMsg('camera unavailable — retrying…');
    clearTimeout(retryTimer);
    retryTimer = setTimeout(() => { if (document.visibilityState === 'visible') start(); }, 10000);
  });

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') start(); else stop();
  });

  // A stream that ends cleanly (camera unplugged, ffmpeg crashed) fires no
  // 'error' event and would leave the last frame up under "Live". The status
  // poll tells us the camera stopped; show that and retry.
  window.gdCameraCheck = (running) => {
    if (running !== false || img.hidden || document.visibilityState !== 'visible') return;
    stop();
    img.hidden = true;
    setMsg('camera unavailable — retrying…');
    retryTimer = setTimeout(start, 10000);
  };
  window.addEventListener('pagehide', stop);

  panel.addEventListener('click', () => {
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement;
    if (fsEl) {
      (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    } else if (panel.requestFullscreen) {
      panel.requestFullscreen().catch(() => {});
    } else if (panel.webkitRequestFullscreen) {
      panel.webkitRequestFullscreen();
    } else if (img.webkitEnterFullscreen) {
      img.webkitEnterFullscreen();
    }
  });

  if (document.visibilityState === 'visible') start();
})();
