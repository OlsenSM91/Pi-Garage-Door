/* Easter eggs. Purely cosmetic: nothing here touches the door, the camera, or the server.
 *   neo / tap the prompt 7x ............ digital rain (The Matrix)
 *   rare white rabbit in the footer ...... "Wake up, <name>..." (The Matrix)
 *   hacktheplanet / long-press prompt .... HACK THE PLANET! (Hackers, 1995)
 *   May 4th / May 5th .................... lightsaber blue / Sith red accent (Star Wars)
 *   10 minutes idle ...................... "Shall we play a game?" (WarGames)
 *   DevTools console ..................... greeting for the curious
 * Dev/test hooks (cosmetic, this browser only): ?rabbit=1 forces the rabbit, ?date=MM-DD fakes
 * today's date, ?idle=MS shortens the WarGames idle time.
 */
(function () {
  'use strict';
  const body = document.body;
  const params = new URLSearchParams(location.search);
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const name = (body.dataset.name || 'Neo').trim() || 'Neo';
  const footerMsg = document.getElementById('footerMsg');
  let footerDefault = footerMsg ? footerMsg.textContent : '';
  let footerTimer = null;

  // ---------- footer messages ----------
  function sayInFooter(text, holdMs) {
    if (!footerMsg) return;
    clearInterval(footerTimer);
    footerMsg.classList.add('typing');
    const done = () => {
      footerMsg.classList.remove('typing');
      if (holdMs) footerTimer = setTimeout(restoreFooter, holdMs);
    };
    if (reduceMotion) { footerMsg.textContent = text; done(); return; }
    let i = 0;
    footerMsg.textContent = '';
    footerTimer = setInterval(() => {
      footerMsg.textContent = text.slice(0, ++i);
      if (i >= text.length) { clearInterval(footerTimer); done(); }
    }, 70);
  }
  function restoreFooter() {
    if (!footerMsg) return;
    clearInterval(footerTimer);
    clearTimeout(footerTimer);
    footerMsg.classList.remove('typing');
    footerMsg.textContent = footerDefault;
  }

  // ---------- DevTools greeting ----------
  try {
    console.log(
      '%c\n  ____ _____ _____ _____ \n / ___| ____|_   _|_   _|\n| |  _|  _|   | |   | |  \n| |_| | |___  | |   | |  \n \\____|_____| |_|   |_|  \n',
      'color:#6ee7a0;font-family:monospace;'
    );
    console.log("%cyou're in the matrix now. the door button is the only real thing here.", 'color:#6ee7a0;font-family:monospace;');
  } catch (_) { /* no console, no problem */ }

  // ---------- May the 4th ----------
  const today = params.get('date') || (function () {
    const d = new Date();
    return String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  })();
  if (today === '05-04') { body.classList.add('may4'); footerDefault = 'may the 4th be with you'; }
  if (today === '05-05') { body.classList.add('may5'); footerDefault = 'revenge of the fifth'; }
  restoreFooter();

  // ---------- digital rain ----------
  let raining = false;
  function digitalRain() {
    if (raining) return;
    if (reduceMotion) { sayInFooter('there is no spoon.', 4000); return; }
    raining = true;
    const canvas = document.createElement('canvas');
    canvas.className = 'egg-rain';
    canvas.setAttribute('aria-hidden', 'true');
    body.prepend(canvas);
    const ctx = canvas.getContext('2d');
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const size = 16;
    let w, h, drops;
    function resize() {
      w = canvas.width = Math.floor(innerWidth * dpr);
      h = canvas.height = Math.floor(innerHeight * dpr);
      drops = Array.from({ length: Math.ceil(w / (size * dpr)) }, () => Math.random() * -h / (size * dpr));
    }
    resize();
    const glyphs = 'ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789:.=*+-<>¦';
    const accent = getComputedStyle(body).getPropertyValue('--accent').trim() || '#6ee7a0';
    let last = 0;
    const started = performance.now();
    function frame(t) {
      if (!raining) return;
      if (t - last > 50) {
        last = t;
        ctx.fillStyle = 'rgba(7, 9, 10, 0.12)';
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = accent;
        ctx.font = (size * dpr) + 'px monospace';
        for (let i = 0; i < drops.length; i++) {
          const ch = glyphs[(Math.random() * glyphs.length) | 0];
          ctx.fillText(ch, i * size * dpr, drops[i] * size * dpr);
          if (drops[i] * size * dpr > h && Math.random() > 0.975) drops[i] = 0;
          drops[i]++;
        }
      }
      if (t - started > 8000) { stop(); return; }
      requestAnimationFrame(frame);
    }
    function stop() {
      canvas.classList.remove('on');
      setTimeout(() => { raining = false; canvas.remove(); }, 1300);
    }
    window.addEventListener('resize', resize);
    requestAnimationFrame(() => canvas.classList.add('on'));
    requestAnimationFrame(frame);
  }

  // ---------- HACK THE PLANET ----------
  let flashing = false;
  function hackThePlanet() {
    if (flashing) return;
    flashing = true;
    const el = document.createElement('div');
    el.className = 'egg-flash';
    el.setAttribute('aria-hidden', 'true');
    el.textContent = 'HACK THE PLANET!';
    body.append(el);
    setTimeout(() => { el.remove(); flashing = false; }, 3100);
  }

  // ---------- typed codes (never while typing into a field) ----------
  let typed = '';
  document.addEventListener('keydown', (e) => {
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (e.ctrlKey || e.metaKey || e.altKey || !e.key || e.key.length !== 1) return;
    typed = (typed + e.key.toLowerCase()).slice(-20);
    if (typed.endsWith('hacktheplanet')) { typed = ''; hackThePlanet(); }
    else if (typed.endsWith('neo')) { typed = ''; digitalRain(); }
  });

  // ---------- prompt: 7 taps = rain, long-press = hack the planet ----------
  const prompt = document.getElementById('prompt');
  if (prompt) {
    let taps = 0, tapTimer = null, pressTimer = null, longPressed = false;
    prompt.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      longPressed = false;
      clearTimeout(pressTimer);
      pressTimer = setTimeout(() => { longPressed = true; taps = 0; hackThePlanet(); }, 900);
    });
    const cancelPress = () => clearTimeout(pressTimer);
    prompt.addEventListener('pointerup', cancelPress);
    prompt.addEventListener('pointerleave', cancelPress);
    prompt.addEventListener('pointercancel', cancelPress);
    prompt.addEventListener('contextmenu', (e) => e.preventDefault());
    prompt.addEventListener('click', () => {
      if (longPressed) { longPressed = false; return; }
      taps++;
      clearTimeout(tapTimer);
      tapTimer = setTimeout(() => { taps = 0; }, 2000);
      if (taps >= 7) { taps = 0; digitalRain(); }
    });
  }

  // ---------- follow the white rabbit ----------
  const lane = document.getElementById('rabbitLane');
  if (lane && (params.get('rabbit') === '1' || Math.random() < 0.05)) {
    setTimeout(() => {
      const r = document.createElement('button');
      r.type = 'button';
      r.className = 'rabbit';
      r.textContent = '\u{1F407}';
      r.setAttribute('aria-label', 'white rabbit');
      r.addEventListener('animationend', () => r.remove());
      setTimeout(() => r.remove(), 10000); // reduced motion: no animationend
      r.addEventListener('click', () => { r.remove(); sayInFooter('Wake up, ' + name + '…', 6000); });
      lane.append(r);
    }, params.get('rabbit') === '1' ? 300 : 4000 + Math.random() * 16000);
  }

  // ---------- WarGames: idle for 10 minutes ----------
  const IDLE_MS = Number(params.get('idle')) || 10 * 60 * 1000;
  let idleTimer = null, idling = false;
  function poke() {
    if (idling) { idling = false; restoreFooter(); }
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => { idling = true; sayInFooter('Shall we play a game?'); }, IDLE_MS);
  }
  ['pointerdown', 'keydown', 'scroll', 'touchstart'].forEach((ev) =>
    document.addEventListener(ev, poke, { passive: true, capture: true }));
  poke();

  window.gdEggs = { digitalRain, hackThePlanet }; // for the curious (and the tests)
})();
