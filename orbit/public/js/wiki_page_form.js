// Formulário «Página do Wiki» na secretaria do Orbit (10-12-2026, o Vítor: «no Wiki ainda vejo a edição antiga»).
// O campo «Conteúdo» é um editor de Markdown em texto; aqui o editor visual (o mesmo da página do Wiki,
// orbit-wiki-editor.js) aparece por cima e grava o mesmo Markdown no campo. Separador «Markdown» para o texto.
frappe.ui.form.on("Wiki Page", {
  refresh(frm) {
    const campo = frm.fields_dict.content;
    if (!campo || !campo.$wrapper) return;
    const montar = () => {
      const w = campo.$wrapper.get(0);
      let caixa = w.querySelector(".orbit-ev-desk");
      if (caixa && caixa.dataset.nome === String(frm.doc.name)) {
        // o mesmo documento: só acerta o texto se mudou por fora (p. ex. recarregado)
        if (frm.__orbit_ev && frm.__orbit_ev.getMarkdown() !== (frm.doc.content || "")) frm.__orbit_ev.setMarkdown(frm.doc.content || "", false);
        return;
      }
      if (caixa) caixa.remove();
      caixa = document.createElement("div");
      caixa.className = "orbit-ev-desk"; caixa.id = "orbit-editor-visual"; caixa.dataset.nome = String(frm.doc.name);
      w.classList.add("orbit-ev-desk-ligado");
      const ctl = w.querySelector(".control-input-wrapper") || w;
      ctl.parentNode.insertBefore(caixa, ctl);
      const inicial = (frm.doc.content || "").trim() === "No Content" ? "" : (frm.doc.content || "");
      let t = null;
      frm.__orbit_ev = window.OrbitWikiEV.criar(caixa, inicial, (md) => {
        clearTimeout(t);
        t = setTimeout(() => { if ((frm.doc.content || "") !== md) frm.set_value("content", md || " "); }, 250);
      });
    };
    // frappe.require não aceita «?v=» (decide o tipo pela terminação): carrega-se por um <script> próprio
    const seguir = () => window.OrbitWikiEV.carregar(montar);
    if (window.OrbitWikiEV) return seguir();
    let s = document.getElementById("orbit-wiki-editor-js");
    if (!s) {
      s = document.createElement("script"); s.id = "orbit-wiki-editor-js";
      s.src = "/assets/orbit/js/orbit-wiki-editor.js?v=2"; document.head.appendChild(s);
    }
    s.addEventListener("load", seguir, { once: true });
  },
});
