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

  // ---------- login page ----------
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
    const SVG_CLOSED = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';
    const SVG_OPEN = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#F59E0B" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/></svg>';
    const SVG_SPIN = '<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>';

    function setState(cls, icon, badge, title, hint) {
      $('sCard').className = 'status-card ' + cls;
      $('sIcon').innerHTML = icon;
      $('sBadge').textContent = badge;
      $('sTitle').textContent = title;
      $('sHint').textContent = hint;
    }

    async function updateStatus() {
      try {
        const r = await fetch('/status', { cache: 'no-store' });
        if (r.status === 401) { location.href = '/login'; return; }
        if (!r.ok) { setState('state-loading', SVG_SPIN, 'Unavailable', 'Status Error', 'Could not read sensor'); return; }
        const d = await r.json();
        if (d.is_open) setState('state-open', SVG_OPEN, 'Warning', 'Door is Open', 'Tap to close the garage');
        else setState('state-closed', SVG_CLOSED, 'Secured', 'Door is Closed', 'Tap to open the garage');
      } catch (e) {
        setState('state-loading', SVG_SPIN, 'Offline', 'No Connection', 'Check your network');
      }
    }
    updateStatus();
    setInterval(() => { if (document.visibilityState === 'visible') updateStatus(); }, 3000);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') updateStatus(); });

    const tForm = $('tForm');
    const tBtn = $('tBtn');
    tForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      tBtn.disabled = true;
      tBtn.innerHTML = '<span>Activating&hellip;</span>';
      try {
        const r = await fetch('/trigger', { method: 'POST', body: new FormData(tForm) });
        if (r.status === 401) { location.href = '/login'; return; }
        if (r.ok) { showToast('Door activated', 'ok'); setTimeout(updateStatus, 600); }
        else {
          let msg = 'Failed to trigger';
          try { msg = (await r.json()).detail || msg; } catch (_) {}
          showToast(msg, 'err');
        }
      } catch (err) {
        showToast('Connection error', 'err');
      } finally {
        setTimeout(() => { tBtn.disabled = false; tBtn.innerHTML = '<span>Activate Door</span>'; }, 2000);
      }
    });
  }
})();
