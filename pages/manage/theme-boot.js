/* 2026-12-25：第一帧之前就把主题属性摆齐。
   以前要等 app.js 的 init() 才设 body[data-theme] / body[data-skin]，
   可那之前 <html data-theme> 还是面板注入的值——两套主题同时生效，
   看起来就是深浅混在一起。这里<body>一出现就同步一次：
   · 本地存过就用存的（dusk / night）
   · 没存过就跟着面板（宿主注入的 html[data-theme]）
   之后 init() 再走一遍同样的值，不会跳。 */
(function () {
  function resolve() {
    var stored = null;
    try { stored = localStorage.getItem('life-theme'); } catch (e) {}
    if (stored === 'night' || stored === 'dark') return 'dark';
    if (stored === 'dusk' || stored === 'light') return 'light';
    var injected = document.documentElement.getAttribute('data-theme');
    if (injected === 'dark') return 'dark';
    return 'light';
  }
  function apply() {
    var value = resolve();
    document.documentElement.dataset.theme = value;
    if (document.body) {
      document.body.dataset.theme = value === 'dark' ? 'night' : 'dusk';
      document.body.dataset.skin = value;
    }
  }
  apply();
  if (!document.body) {
    // 脚本万一被挪到 <head> 里，等 body 出生补一次
    new MutationObserver(function (_, observer) {
      if (document.body) { apply(); observer.disconnect(); }
    }).observe(document.documentElement, { childList: true });
  }
})();
