// Wiki com o aspecto do Orbit (10-12-2026, auditoria #19b).
// 1) Claro/escuro: o Wiki guarda a escolha em localStorage «darkMode» ("true"/"false") e o /orbit em
//    «orbit.tema» ("light"/"dark"); sem escolha, os dois seguem o sistema. Aqui o «darkMode» passa a ser
//    copiado do Orbit ANTES de o Wiki o ler (o wiki.bundle só o lê quando a página fica pronta), e o botão
//    sol/lua do Wiki grava também no Orbit — uma só escolha para as duas.
// 2) Cabeçalho da app como no /orbit: ícone da app, «Wiki» e o subtítulo, em vez do logótipo do espaço.
//    O ícone vai como fundo (não <img>): o botão sol/lua do Wiki troca o src de qualquer imagem da marca.
// Nenhum ficheiro da app wiki é alterado. Só age nas páginas do Wiki (as que têm .wiki-navbar).
(function () {
  "use strict";
  var ORBIT = "orbit.tema", WIKI = "darkMode";
  function ler(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function gravar(k, v) { try { if (v === null) { localStorage.removeItem(k); } else { localStorage.setItem(k, v); } } catch (e) {} }

  var tema = ler(ORBIT);
  if (tema === "dark" || tema === "light") { gravar(WIKI, tema === "dark" ? "true" : "false"); }
  else { gravar(WIKI, null); }

  function montar() {
    if (!document.querySelector(".wiki-navbar")) { return; }
    // O botão sol/lua do Wiki: depois de o Wiki trocar a classe do body, a mesma escolha vai para o Orbit.
    document.addEventListener("click", function (e) {
      if (!e.target.closest || !e.target.closest(".sun-moon-container")) { return; }
      setTimeout(function () {
        var escuro = document.body.classList.contains("dark");
        gravar(ORBIT, escuro ? "dark" : "light");
      }, 0);
    }, true);

    var marca = document.querySelector(".wiki-navbar .navbar-brand");
    if (marca && !marca.querySelector(".orbit-wiki-nome")) {
      marca.innerHTML = '<span class="orbit-wiki-logo" aria-hidden="true"></span>' +
        '<span class="orbit-wiki-nome">Wiki<small>Base de conhecimento</small></span>';
      marca.setAttribute("aria-label", "Wiki");
    }
  }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", montar); } else { montar(); }
})();
