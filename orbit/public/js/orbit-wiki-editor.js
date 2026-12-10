// Editor visual do Wiki (10-12-2026, pedido do Vítor: «escrever tipo Word, com imagens, emojis e ícones»).
// O Wiki 2.0 só tem um editor de Markdown em texto (Ace). Aqui, quando se entra em edição, aparece por cima um
// editor visual (Toast UI Editor, MIT) que GRAVA O MESMO MARKDOWN: cada alteração é escrita no editor do Wiki, por
// isso «Gravar», rascunhos e revisões do Wiki continuam a ser os dele, e o Wiki, o centro de ajuda dos sites, o
// portal e o assistente continuam a ler as páginas como antes. Separador «Markdown» para quem preferir o texto.
// O pacote (590 KB) só se carrega quando se edita. Nenhum ficheiro da app wiki é alterado.
//
// Blocos da casa (Markdown simples, lidos em qualquer sítio):
//   Passos   → lista numerada (o Wiki e o centro de ajuda mostram-na em cartões numerados)
//   Nota/Dica/Atenção → citação começada por «ℹ️ **Nota:**», «💡 **Dica:**», «⚠️ **Atenção:**» (caixas de cor)
(function () {
  "use strict";
  if (window.__orbitWikiEditor) { return; }
  window.__orbitWikiEditor = true;
  var BASE = "/assets/orbit/editor-visual/", VER = "2";
  var vis = null, ace = null, aEscrever = false, montado = false;

  var EMOJIS = ["✅", "❌", "⚠️", "💡", "ℹ️", "📌", "📍", "👉", "➡️", "⭐", "🔔", "📅", "⏱️", "📞", "📧", "💬", "📄", "📁",
    "🔒", "🔑", "🛠️", "⚙️", "💻", "📱", "🖨️", "🌐", "🛒", "📦", "🚚", "💶", "🧾", "📈", "🎯", "🚀", "👍", "🙂", "❓", "❗"];

  function carregar(cb) {
    if (window.OrbitEditorVisual) { return cb(); }
    [BASE + "toastui-editor.css"].concat(escuro() ? [BASE + "toastui-editor-dark.css"] : []).forEach(function (h) {
      var l = document.createElement("link"); l.rel = "stylesheet"; l.href = h + "?v=" + VER; document.head.appendChild(l);
    });
    var s = document.createElement("script"); s.src = BASE + "orbit-editor-visual.js?v=" + VER; s.onload = cb;
    document.head.appendChild(s);
  }

  function linguaPt(E) {
    E.setLanguage("pt-PT", {
      Markdown: "Markdown", WYSIWYG: "Visual", Write: "Escrever", Preview: "Pré-visualizar", Headings: "Títulos",
      Paragraph: "Parágrafo", Bold: "Negrito", Italic: "Itálico", Strike: "Riscado", Code: "Código", Line: "Linha",
      Blockquote: "Citação", "Unordered list": "Lista com marcas", "Ordered list": "Lista numerada", Task: "Tarefa",
      Indent: "Aumentar recuo", Outdent: "Diminuir recuo", "Insert link": "Inserir ligação",
      "Insert CodeBlock": "Inserir bloco de código", "Insert table": "Inserir tabela", "Insert image": "Inserir imagem",
      Heading: "Título", "Image URL": "Endereço da imagem", "Select image file": "Escolha uma imagem",
      "Choose a file": "Escolher ficheiro", "No file": "Nenhum ficheiro", Description: "Descrição", OK: "OK",
      More: "Mais", Cancel: "Cancelar", File: "Ficheiro", URL: "Endereço", "Link text": "Texto da ligação",
      "Add row to up": "Linha acima", "Add row to down": "Linha abaixo", "Add column to left": "Coluna à esquerda",
      "Add column to right": "Coluna à direita", "Remove row": "Apagar linha", "Remove column": "Apagar coluna",
      "Align column to left": "Alinhar à esquerda", "Align column to center": "Centrar", "Align column to right": "Alinhar à direita",
      "Remove table": "Apagar tabela", "Would you like to paste as table?": "Colar como tabela?", "Text color": "Cor do texto",
      "Auto scroll enabled": "Deslocação sincronizada", "Auto scroll disabled": "Sem deslocação sincronizada",
      "Choose language": "Linguagem", Rows: "Linhas", Columns: "Colunas"
    });
  }

  // Imagens coladas, arrastadas ou escolhidas: ficam no Orbit (ficheiro público, pasta «Wiki»).
  function enviarImagem(blob, cb) {
    var f = new FormData();
    f.append("file", blob, blob.name || ("imagem-" + Date.now() + ".png"));
    f.append("is_private", "0"); f.append("folder", "Home");
    fetch("/api/method/upload_file", { method: "POST", body: f, credentials: "same-origin",
      headers: { "X-Frappe-CSRF-Token": (window.frappe && frappe.csrf_token) || "" } })
      .then(function (r) { return r.json(); })
      .then(function (j) { if (j && j.message && j.message.file_url) { cb(j.message.file_url, (blob.name || "").replace(/\.[a-z0-9]+$/i, "")); } else { alert("A imagem não foi gravada."); } })
      .catch(function () { alert("A imagem não foi gravada."); });
  }

  function botao(nome, texto, titulo, accao) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "toastui-editor-toolbar-icons orbit-ev-bt orbit-ev-" + nome; b.textContent = texto;
    b.setAttribute("aria-label", titulo); b.title = titulo; b.style.backgroundImage = "none"; b.style.margin = "0";
    b.addEventListener("click", accao);
    return { name: nome, tooltip: titulo, el: b };
  }

  function inserir(md) {
    if (vis.isWysiwygMode()) { vis.changeMode("markdown", true); vis.insertText(md); vis.changeMode("wysiwyg", true); }
    else { vis.insertText(md); }
    vis.focus();
  }

  function caixa(tipo) {
    var C = { nota: "ℹ️ **Nota:** ", dica: "💡 **Dica:** ", atencao: "⚠️ **Atenção:** " }[tipo];
    return function () { inserir("\n\n> " + C + "escreva aqui\n\n"); };
  }

  var painel = null;
  function emojis(e) {
    if (painel) { painel.remove(); painel = null; return; }
    painel = document.createElement("div"); painel.className = "orbit-ev-emojis";
    EMOJIS.forEach(function (x) {
      var b = document.createElement("button"); b.type = "button"; b.textContent = x;
      b.addEventListener("click", function () { vis.insertText(x); painel.remove(); painel = null; vis.focus(); });
      painel.appendChild(b);
    });
    var r = e.currentTarget.getBoundingClientRect();
    painel.style.top = (r.bottom + window.scrollY + 6) + "px"; painel.style.left = Math.max(8, r.left + window.scrollX - 120) + "px";
    document.body.appendChild(painel);
  }
  document.addEventListener("click", function (e) {
    if (painel && !e.target.closest(".orbit-ev-emojis, .orbit-ev-emoji")) { painel.remove(); painel = null; }
  });

  function escuro() {
    return document.body.classList.contains("dark") || document.documentElement.getAttribute("data-theme") === "dark";
  }
  // Cria o editor visual dentro de `caixaEl`; `aoMudar(md)` recebe o Markdown a cada alteração.
  function criar(caixaEl, md, aoMudar) {
    var E = window.OrbitEditorVisual; linguaPt(E);
    vis = new E({
      el: caixaEl, height: "70vh", initialEditType: "wysiwyg", previewStyle: "tab", language: "pt-PT",
      usageStatistics: false, autofocus: false, theme: escuro() ? "dark" : "light",
      initialValue: md || "", placeholder: "Escreva aqui. Cole imagens ou arraste-as para a página.",
      toolbarItems: [
        ["heading", "bold", "italic", "strike"],
        ["ul", "ol", "task", "quote"],
        [botao("passos", "1·2·3", "Passos numerados", function () { inserir("\n\n## Passos\n\n1. Primeiro passo\n2. Segundo passo\n\n"); }),
         botao("nota", "ℹ️", "Caixa de nota", caixa("nota")), botao("dica", "💡", "Caixa de dica", caixa("dica")),
         botao("atencao", "⚠️", "Caixa de atenção", caixa("atencao")), botao("emoji", "🙂", "Emojis e ícones", emojis)],
        ["table", "image", "link", "hr"],
        ["code", "codeblock"]
      ],
      hooks: { addImageBlobHook: enviarImagem },
      events: { change: function () { aoMudar(vis.getMarkdown()); } }
    });
    return vis;
  }

  function montar() {
    var el = document.getElementById("wiki-editor");
    ace = el && el.env && el.env.editor;
    if (!ace || montado) { return; }
    montado = true;
    var caixaEl = document.createElement("div"); caixaEl.id = "orbit-editor-visual";
    el.parentNode.insertBefore(caixaEl, el);
    document.body.classList.add("orbit-ev-ligado");
    criar(caixaEl, ace.getValue(), function (md) {
      aEscrever = true;
      try { ace.setValue(md, 1); } finally { aEscrever = false; }
    });
    // Se o Wiki puser outro texto no editor dele (rascunho guardado, outra página), o visual acompanha.
    ace.session.on("change", function () {
      if (aEscrever) { return; }
      clearTimeout(montar.t);
      montar.t = setTimeout(function () { if (vis.getMarkdown() !== ace.getValue()) { vis.setMarkdown(ace.getValue(), false); } }, 150);
    });
  }

  function emEdicao() {
    var ed = document.querySelector(".wiki-editor");
    return ed && !ed.classList.contains("hide") && ed.offsetParent !== null;
  }
  function vigiar() {
    if (!document.querySelector(".wiki-navbar") || !document.querySelector(".wiki-editor")) { return; }
    var tentar = function () { if (!montado && emEdicao()) { carregar(function () { setTimeout(montar, 50); }); } };
    new MutationObserver(tentar).observe(document.body, { attributes: true, subtree: true, attributeFilter: ["class"] });
    tentar();
  }
  // Para o formulário «Página do Wiki» da secretaria (wiki_page_form.js)
  window.OrbitWikiEV = { carregar: carregar, criar: criar };
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", vigiar); } else { vigiar(); }
})();
