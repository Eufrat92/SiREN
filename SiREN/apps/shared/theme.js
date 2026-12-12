// SiREN UI settings: theme / accent / density. Plain script (no module) loaded in <head>
// so attributes land on <html> before first paint. Persists to localStorage (UI-only prefs).
// Other code can react via: window.addEventListener('siren:ui', e => e.detail) and window.sirenUI.get().
(() => {
  const KEY = 'siren.ui';
  const DEF = { theme: 'noir', accent: 'emerald', density: 'comfy' };
  const OPT = {
    theme:   [['noir', 'Noir'], ['terminal', 'Terminal']],
    accent:  [['emerald', 'Emerald', '#3ddc84'], ['lime', 'Lime', '#b6f04a'], ['mint', 'Mint', '#6ee7b7']],
    density: [['comfy', 'Nyaman'], ['compact', 'Padat']],
  };
  const LABEL = { theme: 'Tema', accent: 'Warna aksen', density: 'Kepadatan' };
  const valid = (k, v) => OPT[k].some((o) => o[0] === v);
  let cfg = { ...DEF };
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || '{}');
    for (const k in DEF) if (valid(k, s[k])) cfg[k] = s[k];
  } catch { /* storage blocked: defaults */ }

  const root = document.documentElement;
  function apply() {
    for (const k in DEF) root.dataset[k] = cfg[k];
    window.dispatchEvent(new CustomEvent('siren:ui', { detail: { ...cfg } }));
  }
  function set(k, v) {
    if (!(k in DEF) || !valid(k, v)) return;
    cfg[k] = v;
    try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch {}
    apply(); sync();
  }
  function reset() { cfg = { ...DEF }; try { localStorage.removeItem(KEY); } catch {} apply(); sync(); }

  let panel, btn;
  function sync() {
    if (!panel) return;
    panel.querySelectorAll('button[data-k]').forEach((b) =>
      b.setAttribute('aria-pressed', String(cfg[b.dataset.k] === b.dataset.v)));
  }
  function toggle(open = panel.hidden) {
    panel.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  }
  function build() {
    btn = document.createElement('button');
    btn.className = 'gear'; btn.type = 'button';
    btn.setAttribute('aria-label', 'Pengaturan tampilan');
    btn.setAttribute('aria-expanded', 'false');
    btn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>';
    (document.querySelector('.top') || document.body).appendChild(btn);

    panel = document.createElement('div');
    panel.className = 'set'; panel.hidden = true;
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Pengaturan tampilan');
    panel.innerHTML = '<h4>Tampilan</h4>' +
      Object.keys(OPT).map((k) => `<div class="grp"><small>${LABEL[k]}</small><div class="opts">` +
        OPT[k].map(([v, l, c]) => `<button type="button" data-k="${k}" data-v="${v}"${c ? ' class="sw"' : ''}>${c ? `<i style="--sw:${c}"></i>` : ''}${l}</button>`).join('') +
        '</div></div>').join('') +
      '<button type="button" class="rst" data-reset>Reset ke bawaan</button>';
    document.body.appendChild(panel);

    btn.addEventListener('click', (e) => { e.stopPropagation(); toggle(); });
    panel.addEventListener('click', (e) => {
      e.stopPropagation();
      const b = e.target.closest('button');
      if (!b) return;
      if (b.hasAttribute('data-reset')) reset(); else set(b.dataset.k, b.dataset.v);
    });
    document.addEventListener('click', () => { if (!panel.hidden) toggle(false); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) { toggle(false); btn.focus(); } });
    sync();
  }

  apply();
  window.sirenUI = { get: () => ({ ...cfg }), set, reset, options: OPT };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build); else build();
})();
