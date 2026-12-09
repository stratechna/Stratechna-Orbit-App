// Wiki em português (auditoria #19, 09-12-2026).
// Os modelos da app Wiki escrevem estes textos sem a função de tradução, por isso o pt.csv não os alcança e os
// ficheiros da Wiki não se mudam. Aqui troca-se só o texto inteiro e exacto dos botões, menus e barras — nunca o
// conteúdo das páginas nem o que se está a escrever — e volta-se a trocar quando a Wiki redesenha (editor, janelas).
(function () {
  if (window.__orbitWikiPt) { return; }
  window.__orbitWikiPt = true;
  var T = {
    "Activity": "Atividade", "Add Group": "Acrescentar grupo", "Approve": "Aprovar", "Bold": "Negrito",
    "Changes to sidebar will be automatically saved": "As alterações à barra lateral são gravadas automaticamente",
    "Close": "Fechar", "Content": "Conteúdo", "Discard": "Descartar", "Disclosure": "Secção recolhível",
    "Draft": "Rascunho", "Edit": "Editar", "Edit Page": "Editar página", "Edit Sidebar": "Editar barra lateral",
    "Enter title for the new Wiki Group": "Escreva o título do novo grupo", "Feedback": "Opinião",
    "Give Feedback": "Dar opinião", "Heading": "Título", "Hide on Sidebar": "Esconder na barra lateral",
    "How can we make it better?": "Como a podemos melhorar?", "How would you rate this page?": "Como avalia esta página?",
    "Image": "Imagem", "Italic": "Itálico", "Left": "Esquerda", "Right": "Direita", "Link": "Ligação",
    "Load Latest Version": "Carregar a versão mais recente", "Load More": "Mostrar mais", "More": "Mais",
    "New Page": "Nova página", "New Wiki Page in the group": "Nova página neste grupo", "Next": "Seguinte",
    "Next Page": "Página seguinte", "On this page": "Nesta página", "Open Contribution": "Abrir contribuição",
    "Open Draft": "Abrir rascunho", "Ordered List": "Lista numerada", "Page Settings": "Definições da página",
    "Preview": "Pré-visualização", "Previous": "Anterior", "Previous Page": "Página anterior", "Quote": "Citação",
    "Reject": "Rejeitar", "Review Changes": "Rever alterações", "Review changes": "Rever alterações",
    "Revisions": "Revisões", "Route": "Endereço", "Save": "Gravar", "Search": "Pesquisar", "Submit": "Submeter",
    "This space has": "Este espaço tem", "Title": "Título", "Toggle Dropdown": "Abrir o menu",
    "Toggle navigation": "Abrir o menu", "Unordered List": "Lista com marcas", "Update": "Atualizar",
    "View Preview": "Ver pré-visualização", "View Raw": "Ver o código", "View Sidebar": "Ver barra lateral",
    "Was this article helpful?": "Este artigo foi útil?", "What's the Wiki Title?": "Qual é o título da página?",
    "Wiki Option Button": "Opções da página", "Wiki Space route (can't be modified)": "Endereço do espaço (não se pode alterar)",
    "edited": "editou", "video": "Vídeo", "Yes": "Sim",
    "Contributions": "Contribuições", "My Drafts": "Os meus rascunhos"
  };
  // O conteúdo das páginas e o que se escreve ficam como estão.
  // Sempre conteúdo: comparação de revisões, pré-visualização, editor de código e campos de escrita.
  var CONTEUDO = ".markdown-preview, .preview-content, .diff-content, .revision-content, .diffmod, .diffins, .diffdel, ins, del, " +
    ".wiki-title, .ace_editor, .ProseMirror, [contenteditable], textarea, pre, code";
  // O corpo da página também é conteúdo, mas a Wiki desenha dentro dele janelas, botões e menus (esses traduzem-se).
  var CORPO = ".from-markdown", MOLDURA = ".modal, .btn, .dropdown-menu, .modal-footer, .page-toc, nav";
  function eConteudo(el) {
    if (!el || el.closest(CONTEUDO)) { return true; }
    var c = el.closest(CORPO);
    if (!c) { return false; }
    var m = el.closest(MOLDURA);
    return !(m && c.contains(m));
  }
  var ATRIBUTOS = ["placeholder", "title", "aria-label"];
  function trocar(raiz) {
    if (!raiz || raiz.nodeType !== 1) { return; }
    var w = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) { return n.parentElement && !eConteudo(n.parentElement) ? 1 : 2; }
    });
    var n;
    while ((n = w.nextNode())) {
      var t = n.nodeValue.trim();
      if (t && T.hasOwnProperty(t)) { n.nodeValue = n.nodeValue.replace(t, T[t]); }
    }
    var els = raiz.querySelectorAll("[placeholder],[title],[aria-label]");
    for (var i = -1; i < els.length; i++) {
      var e = i < 0 ? raiz : els[i];
      if (!e.getAttribute || (eConteudo(e) && !(e.matches && e.matches("input")))) { continue; }
      for (var j = 0; j < ATRIBUTOS.length; j++) {
        var v = e.getAttribute && e.getAttribute(ATRIBUTOS[j]);
        if (v && T.hasOwnProperty(v.trim())) { e.setAttribute(ATRIBUTOS[j], T[v.trim()]); }
      }
    }
  }
  function eWiki() {
    return !!document.querySelector(".wiki-navbar, .wiki-content, [data-wiki-page], .wiki-editor, .doc-sidebar");
  }
  function arrancar() {
    if (!eWiki()) { return; }
    trocar(document.body);
    var fila = [], pendente = false;
    new MutationObserver(function (ms) {
      for (var i = 0; i < ms.length; i++) {
        fila.push(ms[i].type === "characterData" ? ms[i].target.parentElement : ms[i].target);
      }
      if (pendente) { return; }
      pendente = true;
      setTimeout(function () {
        pendente = false;
        var lote = fila; fila = [];
        for (var k = 0; k < lote.length; k++) { trocar(lote[k]); }
      }, 50);
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", arrancar); } else { arrancar(); }
})();
