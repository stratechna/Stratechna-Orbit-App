// Wiki: leitura (10-12-2026). Completa o CSS «leitura confortável» do orbit.css:
//  - citações começadas por ℹ️ / 💡 / ⚠️ passam a caixas de nota, dica e atenção;
//  - o «Onde:» do topo dos artigos de ajuda passa a etiqueta;
//  - o ❓ à frente dos títulos das páginas de ajuda sai do título, da barra lateral e dos botões anterior/seguinte;
//  - «last updated …» em português («Atualizado ontem»).
// O Wiki troca o conteúdo sem recarregar a página (barra lateral), por isso volta a correr quando o conteúdo muda.
(function () {
  "use strict";
  if (window.__orbitWikiLeitura) { return; }
  window.__orbitWikiLeitura = true;
  var CAIXAS = [["ℹ", "ow-nota"], ["💡", "ow-dica"], ["⚠", "ow-atencao"]];
  var TEMPO = [[/^just now$/, "agora mesmo"], [/^yesterday$/, "ontem"], [/^(\d+) minutes? ago$/, "há $1 min"],
    [/^(\d+) hours? ago$/, "há $1 h"], [/^1 hour ago$/, "há 1 h"], [/^(\d+) days ago$/, "há $1 dias"],
    [/^(\d+) weeks? ago$/, "há $1 semanas"], [/^(\d+) months? ago$/, "há $1 meses"], [/^(\d+) years? ago$/, "há $1 anos"]];
  function semPergunta(el) {
    if (!el) { return; }
    var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) { if (/^\s*❓\s*/.test(n.nodeValue)) { n.nodeValue = n.nodeValue.replace(/^(\s*)❓\s*/, "$1"); } }
  }
  function arrumar() {
    var c = document.querySelector(".wiki-content");
    if (c) {
      c.querySelectorAll("blockquote").forEach(function (b) {
        var t = (b.textContent || "").trim();
        CAIXAS.forEach(function (k) { if (t.indexOf(k[0]) === 0) { b.classList.add(k[1]); } });
      });
      var p = c.querySelector(":scope > p");
      if (p && /^Onde:/.test((p.textContent || "").trim())) { p.classList.add("ow-onde"); }
    }
    document.querySelectorAll(".wiki-title, .doc-sidebar .sidebar-item, .wiki-footer, .page-toc, title").forEach(semPergunta);
    var u = document.querySelector(".user-contributions");
    if (u && !u.dataset.owPt) {
      var m = (u.textContent || "").match(/last updated (.+)$/);
      if (m) {
        var q = m[1].trim(), r = q;
        TEMPO.forEach(function (t) { if (t[0].test(q)) { r = q.replace(t[0], t[1]); } });
        var w = document.createTreeWalker(u, NodeFilter.SHOW_TEXT), n;
        while ((n = w.nextNode())) { if (/last updated/.test(n.nodeValue)) { n.nodeValue = n.nodeValue.replace(/last updated .+$/, "Atualizado " + r); } }
        u.dataset.owPt = "1";
      }
    }
  }
  function vigiar() {
    if (!document.querySelector(".wiki-navbar")) { return; }
    arrumar(); setTimeout(arrumar, 300); setTimeout(arrumar, 1200);
    var c = document.querySelector(".wiki-page-content") || document.body, t = null;
    new MutationObserver(function () { clearTimeout(t); t = setTimeout(arrumar, 60); }).observe(c, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", vigiar); } else { vigiar(); }
})();
