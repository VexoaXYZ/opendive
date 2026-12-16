// Headless check of the HUD pages, v2 (run by tests/test_ui.py when node + playwright are installed):
//   node tests/ui_dom_check.js fastcu/ui/hud
// 1. demo.html and preview.html, light and dark: the DOM of the capsule, the card, the ring and the simulated
//    desktop at about fifty moments over every recorded scenario; the capsule never changes size; nothing of v1 is in the
//    page; no request leaves file://; the console has no errors.
// 2. index.html and ring.html (the Mac pages) on their own, with events fed by hand and the commands they
//    send read back through the bridge: visibility, the card (armed late, never answers itself), typed
//    input, the voice level, the stop control, the ring's timing, the opaque fallback.
const path = require('path');
const { chromium } = require('playwright');
const hud = path.resolve(process.argv[2]);
const url = (f, q) => 'file://' + path.join(hud, f) + (q || '');

const LOCAL = 'Needs the online agent. Local only is on.';
const TYPED = 'i will be there at five and bring the snacks';
// [scenario, seconds, what must be true there]: s = the HUD and the ring, d = the simulated desktop
const checks = [
  // open spotify and play some music: the app opens mid-sentence; the capsule only carries the caption
  ['spotify', 0.3, (s, d) => !s.visible && s.state === 'idle' && d.open === 'finder' && d.front === 'Finder'],
  ['spotify', 0.9, (s, d) => s.visible && s.state === 'listening' && s.line === 'placeholder' && s.words === ''],
  ['spotify', 1.9, (s, d) => s.state === 'acting' && s.line === 'caption' && s.words === 'open spotify' && s.hit === 'spotify' &&
    d.open === 'finder'],
  ['spotify', 2.5, (s, d) => s.state === 'listening' && s.words === 'open spotify' && s.hit === '' && d.open === 'finder spotify' &&
    d.front === 'Spotify' && !d.playing && s.msg === '' && s.ring === 0],
  ['spotify', 3.2, (s, d) => s.words === 'open spotify and play some music' && !d.playing],
  ['spotify', 4.2, (s, d) => s.state === 'listening' && s.line === 'caption' && d.playing && s.msg === '' && !s.card],
  ['spotify', 6.2, (s, d) => !s.visible && s.state === 'idle' && s.words === '' && d.playing],
  // live typing: the text appears in the document, not in the capsule
  ['typing', 2.0, (s, d) => s.state === 'typing' && s.hit === 'i' && d.front === 'TextEdit' && d.textedit === ''],
  ['typing', 4.3, (s, d) => s.state === 'typing' && s.line === 'caption' && d.textedit === 'i will be there at five' && s.msg === ''],
  ['typing', 6.0, (s, d) => s.state === 'listening' && d.textedit === TYPED && s.words === 'type ' + TYPED && s.msg === ''],
  ['typing', 7.9, (s, d) => !s.visible && d.textedit === TYPED],
  // a ring at the element, once (Act: no label); the app reacts
  ['ring', 1.6, (s, d) => s.words === 'go back' && s.ring === 0 && d.folder === 'Downloads'],
  ['ring', 1.85, (s, d) => s.ring === 1 && s.ringLabel === '' && String(s.ringBox) === '325,74,40,38' && s.hit === 'back' && d.folder === 'Home'],
  ['ring', 2.6, (s, d) => s.ring === 0 && s.rings === 0 && s.msg === '' && d.folder === 'Home'],
  ['ring', 5.5, (s, d) => s.words === 'make a new folder' && s.hit === 'folder' && d.first === 'untitled folder' && d.sel === 1 && d.rows === 7 && s.ring === 0],
  ['ring', 7.8, (s, d) => !s.visible],
  // the confirmation card: only when one is needed; armed after 300 ms; gone when answered
  ['confirm', 2.3, (s, d) => !s.card && !d.trashEmpty],
  ['confirm', 2.5, (s, d) => s.card && !s.armed && s.state === 'confirming' && s.what === 'Choose Finder › Empty Trash…' &&
    s.why === 'This cannot be undone.' && s.full === '' && s.buttons === 'Cancelesc|Confirmreturn' && !d.trashEmpty],
  ['confirm', 3.0, (s, d) => s.card && s.armed && s.words === 'empty the trash' && !d.trashEmpty],
  ['confirm', 4.0, (s, d) => !s.card && s.state === 'listening' && s.msg === '' && d.trashEmpty],
  ['confirm', 7.0, (s, d) => s.state === 'typing' && !s.card && d.front === 'Terminal' && d.terminal === 'git'],
  ['confirm', 8.5, (s, d) => s.card && s.armed && s.what === 'Run in Terminal' && s.full === 'git push origin main' &&
    s.state === 'confirming' && d.terminal === 'git push origin main'],
  ['confirm', 9.6, (s, d) => !s.card && s.line === 'message' && s.msg === 'Cancelled' && s.sub === 'the typed text was removed' &&
    s.tone === '' && d.terminal === ''],
  // failures: one line in the caption's place, then it goes
  ['failure', 2.5, (s, d) => d.open === 'finder spotify' && s.msg === ''],
  ['failure', 5.0, (s, d) => s.line === 'message' && s.tone === 'warn' && s.msg === 'Can’t turn Do Not Disturb on or off yet' &&
    s.title.includes('no public API') && !d.playing && !s.card],
  // the next command starts while the message is up: the line goes back to the words (the detail is dropped)
  ['failure', 6.5, (s, d) => s.line === 'caption' && s.words === 'go to' && s.msg === ''],
  ['failure', 9.0, (s, d) => s.line === 'message' && s.tone === 'warn' && s.msg === 'Couldn’t go to taxes folder' && d.folder === 'Downloads'],
  ['failure', 10.0, (s, d) => s.tone === 'warn' && s.msg === 'No folder named \'taxes folder\' in the home folder'],
  // a wrong start: what was typed is taken back, and the command needs the online agent
  ['wrong-start', 3.0, (s, d) => s.state === 'typing' && d.textedit === 'out a reply' && s.msg === ''],
  ['wrong-start', 4.8, (s, d) => s.line === 'message' && s.msg === 'Took back the typed text' && d.textedit === ''],
  ['wrong-start', 6.3, (s, d) => s.line === 'message' && s.msg === LOCAL && s.tag === ''],
  // Show me: the tag, the ring lingers with its label, nothing happens on the desktop, nothing asks
  ['show-me', 0.9, (s, d) => s.visible && s.tag === 'Show me' && s.line === 'placeholder'],
  ['show-me', 2.2, (s, d) => s.ring === 1 && s.ringLabel === 'Would press Back' && s.tag === 'Show me' && s.msg === '' && d.folder === 'Downloads'],
  ['show-me', 3.5, (s, d) => s.ring === 1 && s.ringLabel === 'Would press Back'],
  ['show-me', 4.6, (s, d) => s.ring === 0 && s.line === 'message' && s.msg === 'Would open Spotify' && d.open === 'finder' && s.tone === ''],
  ['show-me', 7.6, (s, d) => !s.card && s.msg === 'Would ask first' && s.sub === 'Empty Trash…' && !d.trashEmpty && s.tag === 'Show me'],
  // hand-off with Local only on: one line
  ['handoff', 2.0, (s, d) => s.words === 'plan my week' && s.msg === ''],
  ['handoff', 4.6, (s, d) => s.line === 'message' && s.msg === LOCAL && s.tag === '' && s.tone === '' && !s.card],
  // the online agent acting (its turns are scripted): the tag, its current step, a ring at its click, a card, one last line
  ['handoff-act', 3.0, (s, d) => s.tag === '' && s.line === 'caption'],
  ['handoff-act', 5.0, (s, d) => s.tag === 'Online' && s.line === 'message' && s.msg === 'Looking at the screen' && s.step],
  ['handoff-act', 6.7, (s, d) => s.msg === 'Click in Finder' && s.ring === 1 && s.ringLabel === '' && String(s.ringBox) === '895,77,32,32'],
  ['handoff-act', 7.5, (s, d) => s.rings === 0 && s.tag === 'Online'],
  ['handoff-act', 9.2, (s, d) => s.msg === 'Press Return' && d.search === 'Screenshot' && d.rows === 3],
  ['handoff-act', 12.0, (s, d) => s.msg === 'Press Cmd+A' && s.state === 'acting' && d.sel === 3 && s.tag === 'Online'],
  ['handoff-act', 14.5, (s, d) => s.card && s.armed && s.what === 'Press Cmd+Delete' && s.why.includes('Trash') && s.state === 'confirming' && d.rows === 3],
  ['handoff-act', 16.0, (s, d) => !s.card && d.rows === 0],
  ['handoff-act', 18.2, (s, d) => s.msg === 'Done' && !s.step && s.tag === 'Online' && s.title.includes('Moved the screenshots') && s.tone === ''],
  ['handoff-act', 19.6, (s, d) => s.msg === 'Moved the screenshots in Downloads to the Trash.' && s.tag === 'Online'],
  // the online agent in Show me: one look, the click is shown with its label, nothing is done
  ['handoff-show', 5.0, (s, d) => s.tag === 'Online' && s.msg === 'Looking at the screen'],
  ['handoff-show', 6.8, (s, d) => s.msg === 'Shown, nothing done' && s.ring === 1 && s.ringLabel === 'Would click in Finder' && !s.card && d.rows === 7 && d.search === ''],
  ['handoff-show', 9.2, (s, d) => s.ring === 0 && s.tag === 'Online'],
];

async function state(p) {
  return p.evaluate(() => {
    const q = s => document.querySelector(s);
    const all = s => [...document.querySelectorAll(s)];
    const txt = s => (q(s) ? q(s).textContent : '');
    const cap = q('.fc-cap');
    const card = q('.fc-card-wrap.open');
    const yes = q('.fc-card button.primary'), no = q('.fc-card button.cancel');
    const win = n => q('#desk .win.' + n);
    const open = n => !!(win(n) && win(n).classList.contains('open'));
    const inner = (n, s) => (win(n) && win(n).querySelector(s) ? win(n).querySelector(s).textContent : '');
    const line = cap.getAttribute('data-line');
    const ring = q('.fc-ring.on');
    return {
      visible: q('.fc-hud').getAttribute('data-visible') === 'true',
      state: cap.getAttribute('data-state'), line, tone: cap.getAttribute('data-tone') || '',
      words: all('.fc-w').map(n => n.textContent).join(' '),
      hit: all('.fc-w.hit').map(n => n.textContent).join(' '),
      msg: line === 'message' ? txt('.fc-msg .main') : '', sub: line === 'message' ? txt('.fc-msg .sub') : '',
      step: line === 'message' && q('.fc-msg').classList.contains('step'), title: q('.fc-msg').title,
      tag: q('.fc-tag').hidden ? '' : txt('.fc-tag'),
      card: !!card, what: card ? txt('.fc-card .what') : '', why: card ? txt('.fc-card .why') : '', full: card ? txt('.fc-card .full') : '',
      armed: !!(card && yes && !yes.disabled && no && !no.disabled),
      buttons: card ? all('.fc-card button').map(n => n.textContent).join('|') : '',
      ring: all('.fc-ring.on').length, rings: all('.fc-ring').length, ringLabel: all('.fc-ring-label.on').map(n => n.textContent).join('|'),
      ringBox: ring ? [ring.offsetLeft, ring.offsetTop, ring.offsetWidth, ring.offsetHeight] : null,
      capW: cap.offsetWidth, capH: cap.offsetHeight,
      capKids: [...cap.children].map(n => n.className.split(' ')[0]).join(' '),
      v1: all('.fc-chip, .fc-typing, .fc-foot, .fc-mode, .fc-handoff, .fc-pill, .fc-badge, .fc-agent, .fc-route, .fc-notice').length,
      desk: q('#desk') ? {
        front: txt('#mb-app'), open: ['finder', 'textedit', 'terminal', 'spotify'].filter(open).join(' '),
        playing: !!(win('spotify') && win('spotify').classList.contains('playing')),
        textedit: inner('textedit', '.txt'), terminal: inner('terminal', '.txt'), folder: inner('finder', '.tool .t'),
        rows: all('#desk .win.finder .row').length, sel: all('#desk .win.finder .row.sel').length,
        first: (q('#desk .win.finder .row .n') || {}).textContent || '', search: inner('finder', '.elem.field .txt'),
        trashEmpty: !!(q('#dock .trash') && q('#dock .trash').classList.contains('empty')),
        simulated: /Simulated desktop/.test(txt('#menubar')) && all('#desk .win .sim').every(n => /^simulated /.test(n.textContent)),
      } : null,
    };
  });
}

(async () => {
  const b = await chromium.launch();
  let fails = 0;
  const fail = (what, got) => { fails++; console.log('FAIL ' + what + (got === undefined ? '' : ': ' + JSON.stringify(got))); };
  const need = (ok, what, got) => { if (!ok) fail(what, got); };
  const watch = (p, errs, name) => {
    p.on('console', m => { if (m.type() === 'error') errs.push(name + ' console: ' + m.text()); });
    p.on('pageerror', e => errs.push(name + ' ' + String(e)));
    p.on('request', r => { if (!r.url().startsWith('file:') && !r.url().startsWith('data:')) errs.push(name + ' network: ' + r.url()); });
  };

  // ---------------------------------------------------------------- 1. the replay and the single-file preview
  const names = new Set(checks.map(c => c[0]));
  for (const page of ['demo.html', 'preview.html']) {
    for (const scheme of ['light', 'dark']) {
      const p = await b.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: scheme });
      const errs = [];
      watch(p, errs, page);
      const sizes = new Set(), kids = new Set();
      for (const [name, t, ok] of checks) {
        await p.goto(url(page, `?bare=1&s=${name}&t=${t}`));
        await p.waitForTimeout(40);
        const s = await state(p), d = s.desk;
        sizes.add(s.capW + 'x' + s.capH);
        kids.add(s.capKids);
        let good = false;
        try { good = ok(s, d); } catch (err) { good = false; }
        if (!good) fail(`${page} ${scheme} ${name}@${t}`, s);
        if (s.v1) fail(`${page} ${name}@${t}: v1 parts in the page`, s.v1);
        if (!d || !d.simulated) fail(`${page} ${name}@${t}: the desktop does not say it is simulated`);
      }
      need(sizes.size === 1 && sizes.has('460x52'), `${page}: the capsule changed size`, [...sizes]);
      need(kids.size === 1 && kids.has('fc-orb fc-line fc-tag fc-stop fc-sr'), `${page}: the capsule has other parts`, [...kids]);
      if (scheme === 'light') {
        const have = await p.evaluate(() => window.fastcuDemo.scripts.map(s => s.name));
        need(have.length === names.size && have.every(n => names.has(n)), `${page}: scenarios without a check`, have);
        // the page with its toolbar says what is simulated and what is scripted
        await p.goto(url(page, '?s=handoff-act&t=5&loop=0'));
        const note = await p.evaluate(() => document.getElementById('s-note').textContent);
        need(/simulated/i.test(note) && /script/i.test(note), `${page}: the online scenario's note`, note);
        await p.goto(url(page, '?s=spotify&t=2&loop=0'));
        const note2 = await p.evaluate(() => document.getElementById('s-note').textContent);
        need(/simulated desktop/.test(note2) && /synthesized/.test(note2), `${page}: the note`, note2);
      }
      need(!errs.length, `${page} ${scheme}`, errs);
      await p.close();
    }
  }

  // ---------------------------------------------------------------- 2. the Mac pages by hand
  const errs = [];
  const boot = async (opt) => {
    const p = await b.newPage({ viewport: { width: 484, height: 320 }, reducedMotion: (opt || {}).reduce ? 'reduce' : 'no-preference' });
    watch(p, errs, 'index.html');
    await p.addInitScript(() => {
      window.sent = [];
      window.fastcu = { bridge: c => window.sent.push(c) };
      window.E = (type, f) => window.fastcu.onEvent(Object.assign({ v: 1, type, t: 0 }, f));
    });
    await p.goto(url('index.html'));
    return p;
  };
  const sent = (p, cmd) => p.evaluate(c => window.sent.filter(x => !c || x.cmd === c), cmd || null);
  const core = async p => (await sent(p)).filter(c => c.cmd !== 'layout' && c.cmd !== 'focus')
    .map(c => c.cmd + (c.answer ? ':' + c.answer : '') + (c.text ? ':' + c.text : '') + (c.on === false ? ':off' : ''));
  const ACTION = { id: 1, candidate: 'app:spotify', kind: 'app', tier: 'safe', label: 'Open Spotify', past: 'Opened Spotify',
    would: 'Would open Spotify', app: 'Spotify', rect: null, words: [0, 1], trigger: 1, own: true, end_signal: null, who: '2b:act', mode: 'act' };

  // -- nothing on screen until it listens; the page rules apply under the CSP (no inline style)
  let p = await boot();
  const page0 = await p.evaluate(() => ({ margin: getComputedStyle(document.body).marginTop, display: getComputedStyle(document.body).display,
    bg: getComputedStyle(document.body).backgroundColor, visible: document.querySelector('.fc-hud').getAttribute('data-visible'),
    op: getComputedStyle(document.querySelector('.fc-cap')).opacity }));
  need(page0.margin === '0px' && page0.display === 'flex' && page0.bg === 'rgba(0, 0, 0, 0)' && page0.visible === 'false' && page0.op === '0',
    'index.html at rest', page0);
  await p.evaluate(() => { E('hello', { mode: 'act', engine: 'fastcu', source: 'live', voice: true }); E('state', { state: 'idle', prev: 'idle' }); });
  need((await sent(p, 'layout')).every(c => c.visible !== true), 'index.html: visible before listening', await sent(p, 'layout'));
  await p.evaluate(() => E('state', { state: 'listening', prev: 'idle' }));
  await p.waitForTimeout(350);
  let lay = (await sent(p, 'layout')).slice(-1)[0];
  need(lay && lay.visible === true && lay.width === 460 && lay.height === 52 && JSON.stringify(lay.surfaces) === '[[0,0,460,52,26]]',
    'index.html: layout while listening', lay);
  let s = await state(p);
  need(s.visible && s.line === 'placeholder' && s.tag === '' && !s.card, 'index.html listening', s);
  // -- the voice level moves the orb, and stops moving it when the events stop
  await p.evaluate(() => E('level', { level: 0.8 }));
  let lv = await p.evaluate(() => [document.querySelector('.fc-cap').classList.contains('has-level'),
    parseFloat(document.querySelector('.fc-orb').style.getPropertyValue('--lvl'))]);
  need(lv[0] && lv[1] > 0.3 && lv[1] <= 1, 'index.html: level', lv);
  await p.waitForTimeout(900);
  need(!(await p.evaluate(() => document.querySelector('.fc-cap').classList.contains('has-level'))), 'index.html: level did not end');
  // -- the caption; an action flashes its trigger word and pulses the orb, and adds nothing else
  await p.evaluate((A) => {
    E('command', { phase: 'start' });
    E('word', { i: 0, text: 'open', revised: false });
    E('word', { i: 1, text: 'spotfy', revised: false });
    E('word', { i: 1, text: 'spotify', revised: true });
    E('action', A);
    E('state', { state: 'acting', prev: 'listening' });
  }, ACTION);
  s = await state(p);
  const fire = await p.evaluate(() => document.querySelector('.fc-orb').classList.contains('fire'));
  need(s.words === 'open spotify' && s.hit === 'spotify' && s.state === 'acting' && s.line === 'caption' && fire && s.msg === '', 'index.html action', s);
  await p.evaluate(() => { E('result', { action: 1, status: 'done', label: 'Opened Spotify', why: '', reason: '', ms: 700 }); E('state', { state: 'listening', prev: 'acting' }); });
  await p.waitForTimeout(1000);
  s = await state(p);
  need(s.words === 'open spotify' && s.hit === '' && s.line === 'caption' && s.msg === '' && s.capKids === 'fc-orb fc-line fc-tag fc-stop fc-sr',
    'index.html after a done action', s);
  // -- a very long caption stays one line in the same capsule
  await p.evaluate(() => 'and then supercalifragilisticexpialidocious pneumonoultramicroscopicsilicovolcanoconiosis please'.split(' ')
    .forEach((w, i) => E('word', { i: 2 + i, text: w, revised: false })));
  const fit = await p.evaluate(() => { const c = document.querySelector('.fc-cap'), l = document.querySelector('.fc-line');
    return [c.offsetWidth, c.offsetHeight, l.classList.contains('overflow'), document.documentElement.scrollWidth <= innerWidth]; });
  need(String(fit) === '460,52,true,true', 'index.html: a long caption', fit);
  // -- the confirmation card: not armed at once, never answers itself, stays until the engine says
  await p.evaluate(() => { E('state', { state: 'confirming', prev: 'acting' });
    E('confirm', { id: 4, action: null, what: 'Empty the Trash', text: null, reason: 'This cannot be undone.', asked: true }); });
  await p.keyboard.press('Enter');                    // too early: the card is not armed yet
  s = await state(p);
  need(s.card && !s.armed && s.what === 'Empty the Trash', 'index.html: the card just opened', s);
  await p.waitForTimeout(1300);                       // no timer answers it
  need(String(await core(p)) === 'ready', 'index.html: something answered the card', await core(p));
  lay = (await sent(p, 'layout')).slice(-1)[0];
  need(lay.surfaces.length === 2 && lay.surfaces[1][4] === 24 && lay.height > 100 && lay.width === 460, 'index.html: layout with the card', lay);
  await p.click('.fc-card button.primary');
  await p.click('.fc-card button.primary', { force: true }).catch(() => {});   // a second click sends nothing more
  s = await state(p);
  need(s.card && String(await core(p)) === 'ready,confirm:yes', 'index.html: confirm', [s.card, await core(p)]);
  await p.evaluate(() => { E('confirm_result', { id: 4, answer: 'yes' }); E('state', { state: 'listening', prev: 'confirming' }); });
  await p.waitForTimeout(500);
  s = await state(p);
  lay = (await sent(p, 'layout')).slice(-1)[0];
  need(!s.card && lay.surfaces.length === 1 && lay.height === 52, 'index.html: the card is gone', [s.card, lay]);
  // Escape says no
  await p.evaluate(() => E('confirm', { id: 5, action: null, what: 'Run in Terminal', text: 'git push origin main', reason: 'It runs a command.', asked: true }));
  await p.waitForTimeout(400);
  await p.keyboard.press('Escape');
  await p.evaluate(() => E('confirm_result', { id: 5, answer: 'no' }));
  await p.waitForTimeout(700);
  need(String(await core(p)) === 'ready,confirm:yes,confirm:no', 'index.html: Escape on the card', await core(p));
  // Show me: a confirmation that was not asked opens nothing
  await p.evaluate(() => E('confirm', { id: 6, action: null, what: 'Empty the Trash', text: null, reason: 'This cannot be undone.', asked: false }));
  need(!(await state(p)).card, 'index.html: a card for asked=false');
  // -- typed input: the capsule becomes a text field; Return sends the whole command; Escape leaves
  await p.click('.fc-cap', { position: { x: 120, y: 20 } });
  s = await state(p);
  need(s.line === 'input' && await p.evaluate(() => document.activeElement === document.querySelector('.fc-input')), 'index.html: the text field', s);
  await p.keyboard.type('open spotify and play some music ');
  await p.keyboard.press('Enter');
  s = await state(p);
  need(String((await core(p)).slice(3)) === 'word:open spotify and play some music,end' && s.line !== 'input',
    'index.html: typed command', [await core(p), s.line]);
  const foc = (await sent(p, 'focus')).map(c => c.on);
  need(foc[0] === true && foc[foc.length - 1] === false, 'index.html: focus commands', foc);
  await p.evaluate(() => window.fastcu.typeInput());  // the shell's type shortcut and menu item
  need((await state(p)).line === 'input', 'index.html: fastcu.typeInput()');
  await p.keyboard.press('Enter');                    // an empty field sends nothing
  await p.keyboard.press('Escape');
  s = await state(p);
  need(s.line !== 'input' && (await core(p)).length === 5, 'index.html: Escape leaves the field', [s.line, await core(p)]);
  // -- the one-line messages
  await p.evaluate(() => { E('command', { phase: 'end', utterance: 'x', stopped: false });
    E('result', { action: null, status: 'failed', label: 'Couldn’t go to taxes folder', why: 'no such folder', reason: 'no folder named taxes', ms: 3 }); });
  s = await state(p);
  need(s.line === 'message' && s.tone === 'warn' && s.msg === 'Couldn’t go to taxes folder' && s.sub === 'no such folder', 'index.html: failure line', s);
  await p.evaluate(() => E('handoff', { text: 'plan my week', connected: false, route: 'local', note: 'Needs the online agent. Local only is on.' }));
  await p.waitForTimeout(1700);                       // the first line keeps its minimum time, then the next one
  s = await state(p);
  need(s.msg === LOCAL && s.tone === '', 'index.html: hand-off line', s);
  await p.waitForTimeout(3300);
  s = await state(p);
  need(s.line !== 'message' && s.visible, 'index.html: the message stayed', s);
  // -- stop: the hover control, Escape twice; "Stopped" for a moment
  await p.hover('.fc-cap');
  await p.click('.fc-stop');
  await p.keyboard.press('Escape');
  await p.keyboard.press('Escape');
  need(String((await core(p)).slice(5)) === 'stop,stop', 'index.html: stop', await core(p));
  await p.evaluate(() => { E('command', { phase: 'start' }); E('state', { state: 'typing', prev: 'listening' }); E('state', { state: 'stopped', prev: 'typing' });
    E('command', { phase: 'end', utterance: '', stopped: true }); E('state', { state: 'idle', prev: 'stopped' }); });
  s = await state(p);
  need(s.msg === 'Stopped' && s.state === 'stopped' && s.words === '' && s.visible, 'index.html: stopped', s);
  // -- not listening: nothing on screen, and the shell is told
  await p.waitForTimeout(2200);
  s = await state(p);
  lay = (await sent(p, 'layout')).slice(-1)[0];
  need(!s.visible && lay.visible === false && lay.surfaces.length === 0, 'index.html: hidden when idle', [s.visible, lay]);
  await p.close();

  // -- Show me and the online agent: the one tag slot
  p = await boot();
  await p.evaluate(() => { E('hello', { mode: 'show', engine: 'fastcu', source: 'live' }); E('state', { state: 'listening', prev: 'idle' }); });
  need((await state(p)).tag === 'Show me', 'index.html: the Show me tag', await state(p));
  await p.evaluate(() => E('mode', { mode: 'act', pending: false }));
  need((await state(p)).tag === '', 'index.html: no tag in Act');
  // Local only / Online hand-off is the menu's: the page only says why a request for online stayed local
  const ROUTE = { mode: 'local', available: false, label: 'claude-opus-5-5 · Anthropic API', why: 'ANTHROPIC_API_KEY is not set' };
  await p.evaluate(R => { E('hello', { mode: 'act', engine: 'fastcu', source: 'live' }); E('state', { state: 'listening', prev: 'idle' });
    E('handoff_mode', R); }, ROUTE);                             // the status right after hello: silent
  need((await state(p)).msg === '', 'index.html: the hand-off status spoke', await state(p));
  await p.waitForTimeout(400);
  await p.evaluate(R => E('handoff_mode', R), ROUTE);            // the answer to the menu's request
  s = await state(p);
  need(s.msg === 'Staying local' && s.sub === 'ANTHROPIC_API_KEY is not set' && s.v1 === 0, 'index.html: staying local', s);
  await p.evaluate(R => E('handoff_mode', Object.assign({}, R, { mode: 'online', available: true, why: '' })), ROUTE);
  await p.waitForTimeout(3300);
  need((await state(p)).msg === '', 'index.html: going online spoke', await state(p));
  // a detail too long to stand beside its line follows it, alone
  await p.evaluate(() => E('result', { action: null, status: 'failed', label: 'Couldn’t go to taxes folder',
    why: 'no folder named \'taxes folder\' in the home folder', reason: '', ms: 3 }));
  s = await state(p);
  need(s.msg === 'Couldn’t go to taxes folder' && s.sub === '' && s.tone === 'warn', 'index.html: a long detail, first beat', s);
  await p.waitForTimeout(1700);
  s = await state(p);
  need(s.msg === 'No folder named \'taxes folder\' in the home folder' && s.tone === 'warn', 'index.html: a long detail, second beat', s);
  await p.waitForTimeout(2800);
  need((await state(p)).msg === '', 'index.html: the detail stayed', await state(p));
  await p.evaluate(() => E('agent', { phase: 'start', label: 'model', mode: 'act', text: '', status: null, steps: 0, calls: 0, input_tokens: 0, output_tokens: 0 }));
  s = await state(p);
  need(s.tag === 'Online' && s.msg === 'Looking at the screen' && s.step, 'index.html: the Online tag', s);
  await p.evaluate(() => E('agent', { phase: 'end', label: 'model', mode: 'act', text: 'All done.', status: 'done', steps: 2, calls: 3, input_tokens: 10, output_tokens: 5 }));
  s = await state(p);
  need(s.tag === 'Online' && s.msg === 'Done' && s.sub === 'All done.' && !s.step, 'index.html: the agent end line', s);
  await p.close();

  // -- no microphone (hello.voice false): listening is the text field; Escape puts the capsule away
  p = await boot();
  await p.evaluate(() => { E('hello', { mode: 'act', engine: 'fastcu', source: 'live', voice: false }); E('state', { state: 'listening', prev: 'idle' }); });
  need((await state(p)).line === 'input', 'index.html: typed-only listening');
  await p.click('.fc-cap', { position: { x: 120, y: 20 } });
  await p.keyboard.press('Escape');
  need(String(await core(p)) === 'ready,listen:off', 'index.html: typed-only Escape', await core(p));
  await p.close();

  // -- reduced motion: the same states, no animation running
  p = await boot({ reduce: true });
  await p.evaluate(() => { E('hello', { mode: 'act', engine: 'fastcu', source: 'live' }); E('state', { state: 'listening', prev: 'idle' }); });
  await p.waitForTimeout(100);
  const anim = await p.evaluate(() => [...document.querySelectorAll('.fc-hud *')].filter(n => getComputedStyle(n).animationName !== 'none').length);
  need(anim === 0 && (await state(p)).visible, 'index.html: reduced motion', anim);
  await p.close();

  // -- the opaque fallback (no transparent web view): the page draws its own solid background
  for (const how of ['url', 'flag']) {
    const o = await b.newPage({ viewport: { width: 484, height: 220 } });
    watch(o, errs, 'index.html opaque');
    if (how === 'flag') await o.addInitScript(() => { window.fastcu = { opaque: true, noReady: true }; });
    await o.goto(url('index.html') + (how === 'url' ? '?opaque=1' : ''));
    const bg = await o.evaluate(() => [document.documentElement.classList.contains('fc-opaque'),
      getComputedStyle(document.body).backgroundColor]);
    need(bg[0] && bg[1] !== 'rgba(0, 0, 0, 0)' && bg[1] !== 'transparent', 'opaque (' + how + ')', bg);
    await o.close();
  }

  // -- ring.html. Act: one pulse at the target, no label, gone soon after the result
  const r = await b.newPage({ viewport: { width: 800, height: 600 } });
  watch(r, errs, 'ring.html');
  await r.goto(url('ring.html'));
  const RING = { v: 1, type: 'action', t: 0, id: 1, candidate: 'el:back-1', kind: 'element', tier: 'change', label: 'Press Back',
    past: 'Pressed Back', would: 'Would press Back', app: 'Finder', rect: [10, 40, 30, 30], words: [1], trigger: 1, own: true,
    end_signal: null, who: '2b:act', mode: 'act' };
  const ringState = () => r.evaluate(() => { const n = document.querySelector('.fc-ring.on');
    return { box: n ? [n.offsetLeft, n.offsetTop, n.offsetWidth, n.offsetHeight] : null, rings: document.querySelectorAll('.fc-ring').length,
      labels: [...document.querySelectorAll('.fc-ring-label')].map(x => x.textContent), bg: getComputedStyle(document.body).backgroundColor }; });
  await r.evaluate(e => window.fastcu.onEvent(e), RING);
  await r.waitForTimeout(120);
  let rs = await ringState();
  need(String(rs.box) === '5,35,40,40' && rs.labels.length === 0 && rs.bg === 'rgba(0, 0, 0, 0)', 'ring.html (Act)', rs);
  await r.evaluate(() => window.fastcu.onEvent({ v: 1, type: 'result', t: 0, action: 1, status: 'done', label: 'Pressed Back', why: '', reason: '', ms: 5 }));
  await r.waitForTimeout(150);
  need((await ringState()).box, 'ring.html (Act): gone at once');
  await r.waitForTimeout(800);
  rs = await ringState();
  need(rs.rings === 0, 'ring.html (Act): the ring stayed', rs);
  // Show me: it lingers, with what would happen
  await r.evaluate(e => { window.fastcu.onEvent(Object.assign({}, e, { id: 2, mode: 'show' }));
    window.fastcu.onEvent({ v: 1, type: 'result', t: 0, action: 2, status: 'dry_run', label: 'Would press Back', why: '', reason: '', ms: 0 }); }, RING);
  await r.waitForTimeout(1300);
  rs = await ringState();
  need(String(rs.box) === '5,35,40,40' && String(rs.labels) === 'Would press Back', 'ring.html (Show me)', rs);
  await r.waitForTimeout(1500);
  rs = await ringState();
  need(rs.rings === 0 && rs.labels.length === 0, 'ring.html (Show me): the ring stayed', rs);
  await r.close();

  need(!errs.length, 'mac pages', errs);
  await b.close();
  console.log(fails ? `${fails} FAILED` : 'ALL OK');
  process.exit(fails ? 1 : 0);
})();
