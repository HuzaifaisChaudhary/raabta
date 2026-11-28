/* Raabta: <script src="https://YOUR-HOST/static/widget/raabta.js" defer></script> */
(() => {
  const script = document.currentScript;
  if (!script || document.getElementById('raabta-widget')) return;
  const origin = new URL(script.src).origin;
  function mount() {
    if (document.getElementById('raabta-widget')) return;
    const host = document.createElement('div'); host.id = 'raabta-widget';
    const shadow = host.attachShadow({mode: 'open'});
    const style = document.createElement('style');
    style.textContent = `:host{all:initial;position:fixed;bottom:20px;right:20px;z-index:2147483000;font-family:system-ui,sans-serif}button{border:0;border-radius:999px;background:#0f766e;color:white;padding:16px 22px;font:600 16px system-ui;cursor:pointer;box-shadow:0 8px 24px #0003}iframe{position:absolute;bottom:72px;right:0;width:min(400px,calc(100vw - 32px));height:min(680px,calc(100dvh - 116px));border:1px solid #d9e6e1;border-radius:20px;background:white;box-shadow:0 10px 40px #0003}iframe[hidden]{display:none}@media(max-width:480px){:host{bottom:16px;right:16px}}`;
    const button = document.createElement('button'); button.textContent = 'رابطہ · Chat';
    button.setAttribute('aria-expanded', 'false'); button.setAttribute('aria-controls', 'raabta-frame');
    const frame = document.createElement('iframe'); frame.hidden = true; frame.id = 'raabta-frame';
    frame.title = 'Raabta clinic assistant'; frame.allow = 'microphone';
    button.onclick = () => {
      if (!frame.src) frame.src = origin + '/?embed=1';
      frame.hidden = !frame.hidden;
      button.setAttribute('aria-expanded', String(!frame.hidden));
      button.textContent = frame.hidden ? 'رابطہ · Chat' : 'Close · بند کریں';
    };
    shadow.addEventListener('keydown', event => {
      if (event.key === 'Escape') { frame.hidden = true; button.setAttribute('aria-expanded', 'false'); button.textContent = 'رابطہ · Chat'; button.focus(); }
    });
    shadow.append(style, frame, button); document.body.append(host);
  }
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount, {once:true});
})();
