// Editor de newsletters de arrastar e largar (F1/F1b, 03-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).
// Mexe só na lista de blocos da campanha (doc.blocos): ordem, acrescentar, duplicar, apagar, campos. O desenho é
// sempre o dos modelos do servidor (orbit.marketing.editor.desenhar), com a identidade da marca — a tela é o email.
// Arrastar pelo arrastar nativo do navegador (sem biblioteca); no telemóvel, ↑ ↓ na barra do bloco.
// F2 (04-12-2026): estilo por bloco (fundo da marca, espaços, esconder), variantes («Desenho»), cabeçalho e rodapé
// como blocos (clica-se neles para trocar o desenho; nunca se tiram — D6), blocos novos e 17 secções prontas.
import { ref, reactive, computed, watch, onMounted, onUnmounted, nextTick } from "./vendor/vue.esm-browser.prod.js";

const CSS_TELA = `
html,body{min-height:100%}
.ob{position:relative;outline:2px solid transparent;outline-offset:-2px;transition:outline-color .1s;cursor:pointer}
.ob:hover{outline-color:rgba(37,99,235,.45)}
.ob.sel{outline-color:#2563eb}
.ob-barra{position:absolute;top:6px;right:6px;z-index:9;display:none;gap:2px;background:#161a1d;border-radius:7px;padding:3px;font-family:system-ui,sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.25)}
.ob:hover>.ob-barra,.ob.sel>.ob-barra{display:flex}
.ob-barra span{color:#fff;font-size:13px;padding:3px 7px;border-radius:5px;cursor:pointer;line-height:1.2;user-select:none}
.ob-barra span:hover{background:#353c43}
.ob-barra .pega{cursor:grab}
.ob-barra .nome{cursor:default;opacity:.7;font-size:11px;padding-top:5px}
.ob-barra .nome:hover{background:none}
.ob-cab,.ob-rod{position:relative}
.trava{position:absolute;top:6px;left:6px;z-index:9;background:rgba(22,26,29,.85);color:#fff;font:11px system-ui,sans-serif;padding:3px 8px;border-radius:6px;display:none}
.ob-cab:hover>.trava,.ob-rod:hover>.trava,.ob:hover .trava{display:block}
.ob-cab,.ob-rod{cursor:pointer}
.linha-largar{height:4px;background:#2563eb;border-radius:2px;margin:2px auto;max-width:640px}
.ob.a-mover{opacity:.35}
[data-campo]{border-radius:3px;transition:box-shadow .1s}
.ob:hover [data-campo]{box-shadow:0 0 0 1px rgba(37,99,235,.25)}
[data-campo][contenteditable=true]{outline:2px solid #2563eb;outline-offset:2px;box-shadow:none;cursor:text;background:rgba(255,255,255,.08)}
.ob-fmt{position:absolute;z-index:20;display:flex;gap:2px;background:#161a1d;border-radius:7px;padding:3px;box-shadow:0 2px 10px rgba(0,0,0,.3);font:13px system-ui,sans-serif}
.ob-fmt span{color:#fff;padding:4px 9px;border-radius:5px;cursor:pointer;user-select:none}
.ob-fmt span:hover{background:#353c43}
.ob-fmt .dica{cursor:default;opacity:.6;font-size:11px;padding-top:6px}
.ob-fmt .dica:hover{background:none}
.ob-btn{cursor:pointer;border-radius:4px}
.ob:hover .ob-btn{outline:1px dashed rgba(37,99,235,.7);outline-offset:3px}
.ob-btn.sel-sub{outline:2px solid #2563eb!important;outline-offset:3px}
.ob-vazio{max-width:600px;margin:18px auto;padding:22px;border:2px dashed #9aa8b0;border-radius:10px;text-align:center;font:14px system-ui,sans-serif;color:#4a5a63;background:#fff}
`;

const novoNome = () => "novo-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7);
const copia = (x) => JSON.parse(JSON.stringify(x));
function avaliarNoBloco(expr, b) {
  if (!expr) return true;
  if (expr.startsWith("eval:")) { try { return !!new Function("doc", "parent", `return (${expr.slice(5)})`)(b, b); } catch (e) { return true; } }
  return !!b[expr];
}

let CATALOGO = null;   // um por página: os campos e as secções não mudam enquanto se trabalha

export function criarMktEditor({ api, toast, carregarFicheiro }) {
  const ed = (m, a = {}, post = false) => api("orbit.marketing.editor." + m, a, post);
  const lp = (m, a = {}) => api("orbit.marketing.loja_produtos." + m, a);

  return {
    props: ["doc", "ro", "gravar"],
    setup(props) {
      // 04-12-2026 (pedido do Vítor): na ficha só se VÊ o email; «Editar» abre o editor no ecrã inteiro (como o
      // Elementor), com «Guardar» e «Fechar». Uma campanha que ainda segue o modelo é desfeita em blocos ao entrar,
      // para cada parte do email ter as suas propriedades.
      const aEditar = ref(false);
      const ver = computed(() => props.ro || !aEditar.value);
      let fotoEntrada = null;
      const cat = ref(CATALOGO);
      const ifr = ref(null);
      const r = ref(null);             // {assunto, html, kb, avisos}
      const aDesenhar = ref(false);
      const sel = ref(null);           // índice do bloco escolhido
      const vista = ref("computador");
      const grupoAberto = ref("Texto");
      const pilha = [], futuro = [];
      const passos = reactive({ atras: 0, frente: 0 });
      const blocos = () => { if (!Array.isArray(props.doc.blocos)) props.doc.blocos = []; return props.doc.blocos; };

      // ── desenhar ──────────────────────────────────────────────────────────────
      let tDes, pedido = 0;
      const desenhar = (espera = 450) => {
        clearTimeout(tDes);
        tDes = setTimeout(async () => {
          const meu = ++pedido; aDesenhar.value = true;
          try {
            const x = await ed("desenhar", { doc: JSON.stringify(props.doc) }, true);
            if (meu === pedido) r.value = x;
          } catch (e) { /* o api() já avisou */ } finally { if (meu === pedido) aDesenhar.value = false; }
        }, espera);
      };

      // ── desfazer / refazer (fotografias da lista de blocos) ─────────────────────
      const foto = () => JSON.stringify(blocos());
      let ultima = null;
      const registar = () => {
        const f = foto(); if (f === ultima) return;
        if (ultima !== null) { pilha.push(ultima); if (pilha.length > 60) pilha.shift(); }
        ultima = f; futuro.length = 0; passos.atras = pilha.length; passos.frente = 0;
      };
      const repor = (f) => { props.doc.blocos = JSON.parse(f); ultima = f; if (sel.value !== null && sel.value >= props.doc.blocos.length) sel.value = null; desenhar(0); };
      const desfazer = () => { if (!pilha.length || ver.value) return; futuro.push(ultima); repor(pilha.pop()); passos.atras = pilha.length; passos.frente = futuro.length; };
      const refazer = () => { if (!futuro.length || ver.value) return; pilha.push(ultima); repor(futuro.pop()); passos.atras = pilha.length; passos.frente = futuro.length; };
      const mudou = () => { registar(); desenhar(); };

      // ── operações sobre a lista ───────────────────────────────────────────────
      const fixo = (b) => !!b && (cat.value?.fixos || ["Cabeçalho", "Rodapé"]).includes(b.tipo);
      const novo = (spec, fonte) => {
        const tipo = typeof spec === "string" ? spec : spec.tipo;
        const b = { name: novoNome(), doctype: "Bloco de Campanha", tipo, ...copia((cat.value?.por_omissao || {})[tipo] || {}) };
        if (typeof spec === "object") Object.assign(b, copia(spec));
        if (fonte && ["Produtos", "Produto em destaque"].includes(tipo)) b.produtos_fonte = fonte;
        if (["Produtos", "Produto em destaque"].includes(tipo) && !(cat.value?.lojas || []).length) b.produtos_fonte = "Montra da campanha";
        return b;
      };
      const inserir = (k, lista) => { if (ver.value) return; blocos().splice(k, 0, ...lista); sel.value = k; mudou(); };
      const noFim = (lista) => inserir(sel.value !== null ? sel.value + 1 : blocos().length, lista);
      const daSeccao = (s) => s.blocos.map((t) => novo(t, s.fonte));
      const mover = (de, para) => {
        if (ver.value || de === para || de + 1 === para) return;
        const l = blocos(); const [b] = l.splice(de, 1); const k = para > de ? para - 1 : para; l.splice(k, 0, b); sel.value = k; mudou();
      };
      // cabeçalho/rodapé: há sempre um; clicar no da marca cria o bloco para se poder trocar o desenho
      const fixar = (tipo) => {
        const l = blocos(); let k = l.findIndex((b) => b.tipo === tipo);
        if (k < 0) { if (ver.value) return; k = tipo === "Cabeçalho" ? 0 : l.length; l.splice(k, 0, novo(tipo)); registar(); desenhar(0); }
        sel.value = k; marcarSel();
      };
      const duplicar = (i) => { const c = copia(blocos()[i]); c.name = novoNome(); delete c.idx; delete c.produtos_fixados; inserir(i + 1, [c]); };
      const apagar = (i) => { if (ver.value) return; blocos().splice(i, 1); sel.value = null; mudou(); };
      const subir = (i) => { if (i > 0) mover(i, i - 1); };
      const descer = (i) => { if (i < blocos().length - 1) mover(i, i + 2); };

      // ── a tela (o email dentro do iframe) ──────────────────────────────────────
      const doc = () => ifr.value && ifr.value.contentDocument;
      const altura = () => setTimeout(() => { const d = doc(); if (d && d.documentElement) ifr.value.style.height = Math.max(420, d.documentElement.scrollHeight + 4) + "px"; }, 40);
      // Um bloco pode desenhar várias secções do MJML (ex.: 6 produtos = 2 linhas): juntam-se num só invólucro.
      const agrupar = (d) => {
        const vistos = {};
        d.querySelectorAll('[class*="ob-"]').forEach((el) => {
          const m = (typeof el.className === "string" ? el.className : "").match(/\bob-(\d+)\b/); if (!m) return;
          if (vistos[m[1]]) { vistos[m[1]].appendChild(el); return; }
          const w = d.createElement("div"); w.className = "ob"; w.dataset.n = m[1];
          el.parentNode.insertBefore(w, el); w.appendChild(el); vistos[m[1]] = w;
          el.classList.remove("ob");
        });
      };
      const contentor = () => { const d = doc(); const p = d && d.querySelector(".ob"); return p ? p.parentNode : null; };
      const obs = () => [...(doc()?.querySelectorAll(".ob") || [])];
      // a posição onde se larga: antes do primeiro bloco cuja metade fica abaixo do rato
      const posicao = (y) => { const l = obs(); for (const el of l) { const q = el.getBoundingClientRect(); if (y < q.top + q.height / 2) return +el.dataset.n; } return blocos().length; };
      let linha = null;
      const mostrarLinha = (k) => {
        const d = doc(); if (!d) return;
        if (!linha || linha.ownerDocument !== d) { linha = d.createElement("div"); linha.className = "linha-largar"; }
        const alvo = obs().find((el) => +el.dataset.n === k);
        if (alvo) alvo.before(linha);
        else { const l = obs(); if (l.length) l[l.length - 1].after(linha); else (d.querySelector(".ob-vazio") || d.querySelector(".ob-rod") || d.body).before(linha); }
      };
      const tirarLinha = () => { if (linha) linha.remove(); };
      const marcarSel = () => {
        obs().forEach((el) => el.classList.toggle("sel", +el.dataset.n === sel.value && !sub.value));
        (doc()?.querySelectorAll(".ob-btn") || []).forEach((a) => a.classList.toggle("sel-sub", +a.dataset.n === sel.value && +a.dataset.qual === sub.value));
      };

      // ── F3: escrever no próprio email (duplo clique num texto da tela) ─────────────────────────────────────
      // Os títulos e botões ficam texto simples; os textos (texto, texto_2) aceitam negrito, itálico e ligação
      // (D5 = a). O servidor limpa tudo ao desenhar (orbit/marketing/rico.py), por isso aqui basta arrumar.
      const RICOS = ["texto", "texto_2"];
      const paraTexto = (sp) => {
        const c = sp.cloneNode(true);
        c.querySelectorAll("br").forEach((x) => x.replaceWith("\n"));
        c.querySelectorAll("div,p").forEach((x) => { x.prepend("\n"); x.replaceWith(...x.childNodes); });
        c.querySelectorAll("span,font").forEach((x) => x.replaceWith(...x.childNodes));
        c.querySelectorAll("strong").forEach((x) => { const b = document.createElement("b"); b.append(...x.childNodes); x.replaceWith(b); });
        c.querySelectorAll("em").forEach((x) => { const b = document.createElement("i"); b.append(...x.childNodes); x.replaceWith(b); });
        c.querySelectorAll("a").forEach((a) => { const h = a.getAttribute("href") || ""; [...a.attributes].forEach((at) => a.removeAttribute(at.name)); if (/^https?:\/\//i.test(h)) a.setAttribute("href", h); else a.replaceWith(...a.childNodes); });
        c.querySelectorAll("*").forEach((x) => { if (!["B", "I", "A"].includes(x.tagName)) x.replaceWith(...x.childNodes); else if (x.tagName !== "A") [...x.attributes].forEach((at) => x.removeAttribute(at.name)); });
        return c.innerHTML.replace(/&nbsp;/g, " ").replace(/\n{3,}/g, "\n\n").trim();
      };
      let aEscrever = null;
      const fecharEscrita = (gravar = true) => {
        const e = aEscrever; if (!e) return; aEscrever = null;
        e.barra && e.barra.remove();
        e.sp.removeAttribute("contenteditable");
        if (!gravar) { desenhar(0); return; }
        const [n, campo, k] = e.sp.dataset.campo.split(":"); const b = blocos()[+n]; if (!b) return;
        let valor = RICOS.includes(campo) ? paraTexto(e.sp) : e.sp.innerText.replace(/\s+/g, " ").trim();
        if (k !== undefined) {
          const ps = String(b[campo] || "").split(/\n\n+/).map((x) => x.trim()).filter(Boolean);
          const partes = valor.split(/\n\n+/).map((x) => x.trim()).filter(Boolean);   // um Enter duplo abre parágrafo novo
          ps.splice(+k, 1, ...partes); valor = ps.join("\n\n");
        }
        if (valor === (b[campo] || "")) return;
        b[campo] = valor; mudou();
      };
      const escreverNoSitio = (sp) => {
        if (ver.value || aEscrever) return;
        const d = doc(); const [n, campo] = sp.dataset.campo.split(":");
        sel.value = +n; marcarSel();
        sp.setAttribute("contenteditable", "true"); sp.focus();
        const rg = d.createRange(); rg.selectNodeContents(sp); rg.collapse(false); const s1 = d.getSelection(); s1.removeAllRanges(); s1.addRange(rg);
        let barra = null;
        if (RICOS.includes(campo)) {
          barra = d.createElement("div"); barra.className = "ob-fmt";
          barra.innerHTML = '<span data-c="bold" title="Negrito (⌘B)"><b>B</b></span><span data-c="italic" title="Itálico (⌘I)"><i>I</i></span><span data-c="link" title="Ligação">🔗</span><span data-c="unlink" title="Tirar a ligação">⌀</span><span class="dica">Enter duplo = parágrafo · Esc cancela</span>';
          barra.addEventListener("mousedown", (ev) => {
            const c = ev.target.closest("[data-c]")?.dataset.c; if (!c) return; ev.preventDefault();
            if (c === "link") { const u = prompt("Endereço da ligação (https://…)", "https://"); if (u && /^https?:\/\/\S+\.\S+/i.test(u)) d.execCommand("createLink", false, u.trim()); }
            else d.execCommand(c);
          });
          const q = sp.getBoundingClientRect();
          barra.style.top = Math.max(0, q.top + d.defaultView.scrollY - 40) + "px"; barra.style.left = Math.max(4, q.left + d.defaultView.scrollX) + "px";
          d.body.appendChild(barra);
        }
        aEscrever = { sp, barra };
        sp.addEventListener("keydown", (ev) => {
          if (ev.key === "Escape") { ev.preventDefault(); fecharEscrita(false); }
          else if (ev.key === "Enter" && !RICOS.includes(campo)) { ev.preventDefault(); sp.blur(); }
          else if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); d.execCommand("insertLineBreak"); }
        });
        sp.addEventListener("blur", () => setTimeout(() => { if (aEscrever && aEscrever.sp === sp && d.activeElement !== sp) fecharEscrita(true); }, 120), { once: false });
      };

      const preparar = () => {
        const d = doc(); if (!d || !d.body) return;
        const st = d.createElement("style"); st.textContent = CSS_TELA; d.head.appendChild(st);
        // F5: simulação do modo escuro que o Gmail (app) e o Outlook forçam — inverte as cores, não as imagens
        if (escuro.value) { const e = d.createElement("style"); e.textContent = "html{filter:invert(1) hue-rotate(180deg);background:#fff}img,[style*='background-image']{filter:invert(1) hue-rotate(180deg)}"; d.head.appendChild(e); }
        // nada na tela navega: as ligações do email só valem no email
        d.addEventListener("click", (e) => { const a = e.target.closest("a"); if (a) e.preventDefault(); }, true);
        d.querySelectorAll("img").forEach((im) => im.addEventListener("load", altura));
        [d.querySelector(".ob-cab"), d.querySelector(".ob-rod")].filter(Boolean).forEach((el) => {
          const t = d.createElement("div"); t.className = "trava";
          t.textContent = el.classList.contains("ob-rod") ? "🔒 Rodapé legal — clique para trocar o desenho" : "Cabeçalho da marca — clique para trocar o desenho";
          el.prepend(t);
          if (!ver.value && !el.classList.contains("ob")) el.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); fixar(el.classList.contains("ob-rod") ? "Rodapé" : "Cabeçalho"); });
        });
        agrupar(d);
        // F5: «Ver como» — esconde os blocos que essa pessoa não vê (o «Mostrar só a» decide-se por pessoa ao sair)
        if (verComo.value) {
          const [lado, seg] = [verComo.value.slice(0, verComo.value.indexOf(":")), verComo.value.slice(verComo.value.indexOf(":") + 1)];
          obs().forEach((el) => {
            const b = blocos()[+el.dataset.n]; if (!b || !b.mostrar_a) return;
            const esta = b.mostrar_a === seg && lado === "dentro";
            const quer = !b.mostrar_modo || b.mostrar_modo.startsWith("A quem está");
            if (esta !== quer) el.style.display = "none";
          });
        }
        if (!ver.value) d.querySelectorAll("[data-campo]").forEach((sp) => {
          sp.title = "Duplo clique para escrever aqui";
          sp.addEventListener("dblclick", (e) => { e.preventDefault(); e.stopPropagation(); escreverNoSitio(sp); });
          sp.addEventListener("click", (e) => { if (sp.isContentEditable) e.stopPropagation(); });
        });
        if (!ver.value && !blocos().length) {
          const v = d.createElement("div"); v.className = "ob-vazio";
          v.textContent = "Esta campanha ainda segue o modelo. Arraste para aqui um bloco ou uma secção da esquerda para a montar por blocos.";
          (d.querySelector(".ob-rod") || d.body.lastElementChild || d.body).before(v);
        }
        if (!ver.value) {
          obs().forEach((el) => {
            const n = +el.dataset.n; const b = blocos()[n]; if (!b) return;
            const barra = d.createElement("div"); barra.className = "ob-barra";
            barra.innerHTML = fixo(b) ? `<span class="nome"></span>` : `<span class="nome"></span><span class="pega" draggable="true" title="Arrastar para mudar de lugar">⠿</span>` +
              `<span data-a="subir" title="Subir">↑</span><span data-a="descer" title="Descer">↓</span>` +
              `<span data-a="dup" title="Duplicar">⧉</span><span data-a="apagar" title="Apagar">✕</span>`;
            barra.querySelector(".nome").textContent = b.tipo + (b.mostrar_a ? ` · ${b.mostrar_modo && !b.mostrar_modo.startsWith("A quem está") ? "não" : "só"} ${b.mostrar_a}` : "");
            barra.addEventListener("click", (e) => {
              const a = e.target.dataset.a; if (!a) return; e.stopPropagation();
              ({ subir, descer, dup: duplicar, apagar })[a](n);
            });
            const pega = barra.querySelector(".pega");
            if (pega) pega.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", "M:" + n); e.dataTransfer.effectAllowed = "move"; el.classList.add("a-mover"); });
            if (pega) pega.addEventListener("dragend", () => { el.classList.remove("a-mover"); tirarLinha(); });
            el.prepend(barra);
            el.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); sub.value = null; sel.value = n; marcarSel(); });
            if (COM_BOTAO[b.tipo]) el.querySelectorAll('[data-campo$=":botao_texto"],[data-campo$=":botao_texto_2"]').forEach((sp) => {
              const a = sp.closest("a") || sp; const qual = sp.dataset.campo.endsWith("_2") ? 2 : 1;
              a.classList.add("ob-btn"); a.dataset.n = n; a.dataset.qual = qual; a.title = "Clique para editar o botão; duplo clique no texto para o escrever";
              a.addEventListener("click", (e) => {
                if (sp.isContentEditable) return;
                e.preventDefault(); e.stopPropagation();
                if (b.tipo === "Botão") { sub.value = null; sel.value = n; marcarSel(); return; }
                pelaTela = sel.value !== n; sel.value = n; abrirBotao(qual);
              });
            });
          });
          d.addEventListener("click", () => { sel.value = null; marcarSel(); });
          d.addEventListener("dragover", (e) => { e.preventDefault(); mostrarLinha(posicao(e.clientY)); });
          d.addEventListener("dragleave", (e) => { if (!e.relatedTarget) tirarLinha(); });
          d.addEventListener("drop", (e) => {
            e.preventDefault(); const k = posicao(e.clientY); tirarLinha();
            const v = e.dataTransfer.getData("text/plain") || "";
            if (v.startsWith("M:")) return mover(+v.slice(2), k);
            if (v.startsWith("T:")) return inserir(k, [novo(v.slice(2))]);
            if (v.startsWith("S:")) { const s = (cat.value?.seccoes || [])[+v.slice(2)]; if (s) inserir(k, daSeccao(s)); }
            if (v.startsWith("G:")) { const g = guardadas.value[+v.slice(2)]; if (g) inserir(k, doGuardado(g)); }
          });
          d.addEventListener("keydown", teclas);
        }
        marcarSel(); altura(); sublinhar();
      };
      watch(() => r.value && r.value.html, async (h) => { if (!h) return; await nextTick(); if (ifr.value) { aEscrever = null; ifr.value.srcdoc = h; } });
      watch(vista, altura);

      // arrastar da paleta (fora da tela)
      const arrastar = (e, v) => { e.dataTransfer.setData("text/plain", v); e.dataTransfer.effectAllowed = "copy"; };

      // ── painel do bloco escolhido ─────────────────────────────────────────────
      const bloco = computed(() => (sel.value !== null ? blocos()[sel.value] : null));
      // 14-12-2026: o painel à maneira do Elementor — separadores Conteúdo / Estilo / Avançado, e o botão de um bloco
      // escolhe-se na tela (ou em «Editar ›») e tem o seu próprio painel (texto e ligação; desenho, cores, tamanho…).
      const aba = ref("conteudo");     // conteudo | estilo | avancado
      const sub = ref(null);           // null = o bloco; 1 ou 2 = o 1.º / 2.º botão do bloco
      let pelaTela = false;
      watch(sel, () => { aba.value = "conteudo"; if (!pelaTela) sub.value = null; pelaTela = false; });
      const COM_BOTAO = { "Botão": [1], "Dois botões": [1, 2], "Imagem com título": [1], "Imagem e texto": [1], "Faixa de chamada": [1], "Produto em destaque": [1] };
      const AVANCADO = ["espaco_cima", "espaco_baixo", "esconder_em", "mostrar_a", "mostrar_modo"];
      const DO_BOTAO = {
        1: { conteudo: ["botao_texto", "url"], estilo: ["bt_desenho", "bt_cor", "bt_cor_livre", "bt_cor_texto", "bt_tamanho", "bt_cantos", "bt_largura"] },
        2: { conteudo: ["botao_texto_2", "url_2"], estilo: ["bt2_desenho", "bt2_cor", "bt2_cor_livre", "bt2_cor_texto", "bt_tamanho", "bt_cantos", "bt_largura"] },
      };
      const ROTULOS = { botao_texto: "Texto do botão", botao_texto_2: "Texto do botão", url: "Ligação", url_2: "Ligação", bt_desenho: "Desenho", bt2_desenho: "Desenho",
        bt_cor: "Cor", bt2_cor: "Cor", bt_cor_livre: "Cor escolhida", bt2_cor_livre: "Cor escolhida", bt_cor_texto: "Cor do texto", bt2_cor_texto: "Cor do texto",
        bt_tamanho: "Tamanho", bt_cantos: "Cantos", bt_largura: "Largura" };
      const doBotao = (c) => /^bt2?_/.test(c.campo) || ["botao_texto", "botao_texto_2", "url_2"].includes(c.campo);
      const abaDe = (c) => (AVANCADO.includes(c.campo) ? "avancado" : /^bt2?_/.test(c.campo) || c.grupo === "Estilo" ? "estilo" : "conteudo");
      const rotulo = (c) => (sub.value || bloco.value?.tipo === "Botão" ? ROTULOS[c.campo] || c.rotulo : c.rotulo);
      const comoLigacao = (b) => b.tipo === "Imagem e texto" && !["Cheio", "Contorno"].includes(b.bt_desenho);
      const botoesDoBloco = computed(() => (bloco.value && bloco.value.tipo !== "Botão" ? COM_BOTAO[bloco.value.tipo] || [] : []));
      const nomeBotao = (q) => (q === 2 ? "2.º botão" : bloco.value?.tipo === "Dois botões" ? "1.º botão" : bloco.value?.tipo === "Imagem e texto" && comoLigacao(bloco.value) ? "Ligação" : "Botão");
      const abrirBotao = (q) => { sub.value = q; aba.value = "conteudo"; nextTick(marcarSel); };
      const voltarAoBloco = () => { sub.value = null; aba.value = "conteudo"; nextTick(marcarSel); };
      const campos = computed(() => {
        const b = bloco.value; if (!b || !cat.value) return [];
        const base = cat.value.campos.filter((c) => (c.tipos ? c.tipos.includes(b.tipo) : c.condicao ? avaliarNoBloco(c.condicao, b) : true));
        if (sub.value) {
          let nomes = DO_BOTAO[sub.value][aba.value] || [];
          if (comoLigacao(b)) nomes = nomes.filter((n) => ["botao_texto", "url", "bt_desenho", "bt_cor", "bt_cor_livre"].includes(n));
          return nomes.map((n) => base.find((c) => c.campo === n)).filter(Boolean);
        }
        return base.filter((c) => {
          if (["Botão", "Dois botões"].includes(b.tipo) && ["variante", "cor_botao"].includes(c.campo)) return false;   // passaram ao estilo do botão
          if (b.tipo !== "Botão" && COM_BOTAO[b.tipo] && (doBotao(c) || (c.campo === "url" && ["Imagem com título", "Faixa de chamada", "Dois botões"].includes(b.tipo)))) return false;
          return abaDe(c) === aba.value;
        });
      });
      // as opções de um Select que valem para este bloco: o «Desenho» do tipo e, nos blocos com cartões, só os fundos claros
      const opcoes = (c) => {
        const b = bloco.value;
        if (c.campo === "variante") return (cat.value?.variantes || {})[b.tipo] || c.opcoes;
        if (c.campo === "bt_desenho" && b.tipo !== "Imagem e texto") return c.opcoes.filter((o) => o !== "Ligação");
        if (c.campo === "fundo" && (cat.value?.so_fundos_claros || []).includes(b.tipo)) return c.opcoes.filter((o) => ["Branco", "Suave"].includes(o));
        return c.opcoes;
      };
      const novoGrupo = (i) => i === 0 || campos.value[i - 1].grupo !== campos.value[i].grupo;
      let tCampo;
      const mexeu = () => { desenhar(600); clearTimeout(tCampo); tCampo = setTimeout(registar, 900); };
      const daLoja = computed(() => bloco.value && ["Produtos", "Produto em destaque"].includes(bloco.value.tipo) && bloco.value.produtos_fonte && bloco.value.produtos_fonte !== "Montra da campanha");
      const aCarregar = ref("");
      const carregarImagem = async (c, ev) => {
        const fi = ev.target.files && ev.target.files[0]; if (!fi) return;
        aCarregar.value = c.campo;
        try {
          bloco.value[c.campo] = await carregarFicheiro(fi, { doctype: "Campanha de Marketing", docname: props.doc.name, privado: 0 });
          mudou();
        } catch (e) { toast(e.message); } finally { aCarregar.value = ""; ev.target.value = ""; }
      };

      // produtos: categorias e escolha à mão
      const cats = ref([]); const procura = ref(""); const achados = ref([]); const escolhidos = ref([]); const aProcurar = ref(false);
      const ids = () => String(bloco.value?.produtos_ids || "").split(/[,\s]+/).filter((x) => /^\d+$/.test(x));
      const lerCategorias = async () => { if (!bloco.value) return; cats.value = await lp("categorias", { loja: bloco.value.loja || "", marca: props.doc.marca || "" }).catch(() => []); };
      const lerEscolhidos = async () => {
        const l = ids(); if (!l.length) { escolhidos.value = []; return; }
        escolhidos.value = await lp("pesquisar", { loja: bloco.value.loja || "", marca: props.doc.marca || "", ids: l.join(",") }).catch(() => []);
      };
      let tProc;
      const procurar = () => {
        clearTimeout(tProc);
        tProc = setTimeout(async () => {
          aProcurar.value = true;
          try { achados.value = await lp("pesquisar", { loja: bloco.value.loja || "", marca: props.doc.marca || "", texto: procura.value }); }
          catch (e) { achados.value = []; } finally { aProcurar.value = false; }
        }, 350);
      };
      const juntar = (p) => {
        const l = ids(); const max = bloco.value.tipo === "Produto em destaque" ? 1 : (cat.value?.maximo_produtos || 6);
        if (l.includes(String(p.id))) return;
        if (l.length >= max) { toast(max === 1 ? "Este bloco mostra um só produto: tire o que está para escolher outro." : `No máximo ${max} produtos por bloco.`); return; }
        bloco.value.produtos_ids = [...l, String(p.id)].join(","); escolhidos.value = [...escolhidos.value, p]; mudou();
      };
      const tirar = (p) => { bloco.value.produtos_ids = ids().filter((x) => x !== String(p.id)).join(","); escolhidos.value = escolhidos.value.filter((x) => x.id !== p.id); mudou(); };
      watch(() => bloco.value && [bloco.value.name, bloco.value.produtos_fonte, bloco.value.loja].join("|"), () => {
        if (!daLoja.value) return;
        if (bloco.value.produtos_fonte === "Categoria") lerCategorias();
        if (bloco.value.produtos_fonte === "Escolher à mão") { lerEscolhidos(); procura.value = ""; procurar(); }
      });

      // ── teclas ────────────────────────────────────────────────────────────────
      const teclas = (e) => {
        if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z") return;
        const t = e.target; if (t && (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable)) return;
        e.preventDefault(); e.shiftKey ? refazer() : desfazer();
      };
      onMounted(async () => {
        if (!cat.value) { CATALOGO = await ed("catalogo").catch(() => null); cat.value = CATALOGO; }
        ultima = foto(); desenhar(0); document.addEventListener("keydown", teclas);
      });
      onUnmounted(() => { document.removeEventListener("keydown", teclas); clearTimeout(tDes); document.body.style.overflow = ""; });
      // quando a ficha volta a carregar (gravar, ciclo), a lista é outra: começa-se de novo o histórico
      watch(() => props.doc.modified, () => { pilha.length = 0; futuro.length = 0; ultima = foto(); passos.atras = 0; passos.frente = 0; desenhar(0); });
      // os campos da campanha fora do editor (marca, modelo, assunto…) também mudam a tela
      watch(() => JSON.stringify({ ...props.doc, blocos: undefined }), () => desenhar(700));

      // ── entrar / guardar / fechar ───────────────────────────────────────────────
      const aAbrir = ref(false);
      const editar = async () => {
        if (props.ro) return;
        aAbrir.value = true;
        try {
          if (!blocos().length) {
            const l = await ed("montar", { doc: JSON.stringify(props.doc) }, true);
            props.doc.blocos = (l || []).map((b) => ({ name: novoNome(), doctype: "Bloco de Campanha", ...b }));
          }
          fotoEntrada = foto(); pilha.length = 0; futuro.length = 0; ultima = fotoEntrada; passos.atras = 0; passos.frente = 0;
          aEditar.value = true; sel.value = null; document.body.style.overflow = "hidden"; desenhar(0); carregarGuardados();
        } finally { aAbrir.value = false; }
      };
      const aGuardar = ref(false);
      const guardar = async () => {
        if (!props.gravar) return;
        if (aEscrever) fecharEscrita(true);
        aGuardar.value = true;
        try { await props.gravar(); fotoEntrada = foto(); versoesAbertas.value = false; } finally { aGuardar.value = false; }
      };
      const fechar = () => {
        if (aEscrever) fecharEscrita(true);
        if (foto() !== fotoEntrada && !confirm("Há alterações por guardar. Fechar e deitá-las fora?")) return;
        if (foto() !== fotoEntrada) props.doc.blocos = JSON.parse(fotoEntrada);
        aEditar.value = false; sel.value = null; document.body.style.overflow = ""; desenhar(0);
      };
      const porGuardar = computed(() => aEditar.value && passos.atras > 0);
      // ao entrar e ao sair a tela tem de voltar a ser preparada (com ou sem barras e escolhas), mesmo com o mesmo HTML
      watch(aEditar, () => { if (r.value && ifr.value) { aEscrever = null; ifr.value.srcdoc = r.value.html; } });

      // ── F4: guardados por marca e versões ───────────────────────────────────────
      const guardadas = ref([]);
      const carregarGuardados = async () => { guardadas.value = await ed("guardados", { marca: props.doc.marca || "" }).catch(() => []) || []; };
      const doGuardado = (g) => g.blocos.map((b) => { const c = novo(b.tipo); Object.assign(c, copia(b)); c.name = novoNome(); return c; });
      const usarGuardado = (g) => {
        if (g.genero === "Email inteiro") {
          if (blocos().length && !confirm(`Trocar o email todo pelo modelo «${g.nome}»? (Pode desfazer.)`)) return;
          props.doc.blocos = doGuardado(g); sel.value = null; mudou();
        } else noFim(doGuardado(g));
      };
      const guardarComo = async (genero) => {
        const lista = genero === "Secção" ? [bloco.value] : blocos().filter((b) => !fixo(b));
        if (!lista.length || !lista[0]) return;
        const nome = prompt(genero === "Secção" ? "Nome desta secção (fica na paleta, em «Guardados»):" : "Nome deste modelo de email:", genero === "Secção" ? (bloco.value.titulo || bloco.value.tipo) : (props.doc.titulo || ""));
        if (!nome) return;
        const soMarca = props.doc.marca && confirm(`Só para a marca «${props.doc.marca}»? (Cancelar = para todas as marcas)`);
        await ed("guardar", { nome, genero, marca: soMarca ? props.doc.marca : "", blocos: JSON.stringify(lista) }, true);
        toast(genero === "Secção" ? "Secção guardada." : "Modelo guardado."); carregarGuardados();
      };
      const apagarGuardado = async (g) => { if (!confirm(`Apagar «${g.nome}» dos guardados?`)) return; await ed("apagar_guardado", { name: g.name }, true); carregarGuardados(); };
      const versoesAbertas = ref(false), versoesLista = ref([]);
      const abrirVersoes = async () => {
        versoesAbertas.value = !versoesAbertas.value;
        if (versoesAbertas.value) versoesLista.value = props.doc.name && !String(props.doc.name).startsWith("new") ? await ed("versoes", { campanha: props.doc.name }).catch(() => []) : [];
      };
      const reporVersao = async (v) => {
        const l = await ed("versao", { name: v.name });
        props.doc.blocos = (l || []).map((b) => { const c = novo(b.tipo); Object.assign(c, copia(b)); c.name = novoNome(); return c; });
        sel.value = null; versoesAbertas.value = false; mudou(); toast("Versão reposta. «Guardar» para a manter.");
      };
      const quando = (d) => { try { return new Date(String(d).replace(" ", "T")).toLocaleString("pt-PT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); } catch (e) { return d; } };

      // ── F5: modo escuro, verificação e IA ───────────────────────────────────────
      const escuro = ref(false);
      const verComo = ref("");
      const publicos = computed(() => [...new Set(blocos().filter((b) => b.mostrar_a).map((b) => b.mostrar_a))]);
      watch(verComo, () => { if (r.value && ifr.value) { aEscrever = null; ifr.value.srcdoc = r.value.html; } });
      watch(escuro, () => { if (r.value && ifr.value) { aEscrever = null; ifr.value.srcdoc = r.value.html; } });
      const verif = ref(null), aVerificar = ref(false);
      const verificar = async () => {
        if (verif.value) { verif.value = null; return; }
        aVerificar.value = true;
        try { verif.value = await api("orbit.marketing.verificar.verificar", { doc: JSON.stringify(props.doc) }, true) || []; }
        finally { aVerificar.value = false; }
      };
      // As palavras de spam do texto ficam sublinhadas na tela (04-12-2026): CSS Custom Highlight, sem mexer no
      // HTML do email — o duplo clique para escrever e o que se grava ficam iguais.
      const sublinhar = () => {
        const w = ifr.value && ifr.value.contentWindow, d = doc();
        if (!w || !d || !d.body || !w.CSS || !w.CSS.highlights || !w.Highlight) return;
        w.CSS.highlights.delete("orbit-spam");
        const palavras = [...new Set((verif.value || []).flatMap((v) => v.palavras || []))].map((p) => p.toLowerCase());
        if (!palavras.length) return;
        if (!d.getElementById("orbit-spam-css")) {
          const st = d.createElement("style"); st.id = "orbit-spam-css";
          st.textContent = "::highlight(orbit-spam){background:#ffe08a;color:#111;text-decoration:underline wavy #c62828}";
          d.head.appendChild(st);
        }
        const faixas = [], it = d.createTreeWalker(d.body, NodeFilter.SHOW_TEXT, {
          acceptNode: (n) => n.parentElement && !n.parentElement.closest(".ob-barra,.trava,style,script") && n.parentElement.offsetParent !== null
            ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT });
        for (let n = it.nextNode(); n; n = it.nextNode()) {
          const t = n.data.toLowerCase();
          for (const p of palavras) for (let i = t.indexOf(p); i >= 0; i = t.indexOf(p, i + p.length)) {
            const r = d.createRange(); r.setStart(n, i); r.setEnd(n, i + p.length); faixas.push(r);
          }
        }
        if (faixas.length) w.CSS.highlights.set("orbit-spam", new w.Highlight(...faixas));
      };
      watch(verif, sublinhar);
      const aReescrever = ref(false);
      const reescrever = async () => {
        const b = bloco.value; if (!b || ver.value) return;
        const pedido = prompt("O que quer mudar neste bloco? (ex.: «mais curto», «tom mais próximo», «realçar a promoção»)\nDeixe vazio para tornar o texto mais claro e apelativo. Gasta créditos de IA da conta.", "");
        if (pedido === null) return;
        aReescrever.value = true;
        try {
          const x = await api("orbit.marketing.ia_bloco.reescrever", { bloco: JSON.stringify(b), pedido, marca: props.doc.marca || "" }, true);
          if (x && x.nao_subscrito) { toast("A IA não está incluída nesta conta. Pode subscrever o serviço «Créditos de IA» no portal da Stratechna."); return; }
          Object.assign(b, (x && x.campos) || {}); mudou(); toast("Bloco reescrito. «Desfazer» repõe o texto de antes.");
        } finally { aReescrever.value = false; }
      };

      const visiveis = (s) => !s.loja || (cat.value?.lojas || []).length;
      return { aba, sub, botoesDoBloco, nomeBotao, abrirBotao, voltarAoBloco, rotulo, aEditar, ver, editar, guardar, fechar, aAbrir, aGuardar, porGuardar, fixo, fixar, opcoes, novoGrupo, cat, ifr, r, aDesenhar, sel, vista, grupoAberto, passos, bloco, campos, daLoja, aCarregar, cats, procura, achados, escolhidos, aProcurar,
        escuro, verComo, publicos, verif, aVerificar, verificar, aReescrever, reescrever, guardadas, usarGuardado, guardarComo, apagarGuardado, versoesAbertas, versoesLista, abrirVersoes, reporVersao, quando,
        preparar, arrastar, novo, noFim, daSeccao, desfazer, refazer, mexeu, mudou, carregarImagem, procurar, juntar, tirar, duplicar, apagar, subir, descer, visiveis, blocos };
    },
    template: `<div :class="{'ed-ecra': aEditar}">
      <div v-if="aEditar" class="ed-topo">
        <b>A editar a mensagem</b><span class="sub">{{ doc.titulo || doc.name }}</span>
        <span class="ed-topo-esp"></span>
        <span class="sub" v-if="porGuardar">Alterações por guardar</span>
        <div class="ed-versoes-w">
          <button class="btn" @click="abrirVersoes">Versões</button>
          <div v-if="versoesAbertas" class="ed-versoes">
            <div v-if="!versoesLista.length" class="sub">Ainda não há versões anteriores. Cada «Guardar» que muda os blocos deixa a versão de antes aqui (as 30 últimas).</div>
            <div v-for="v in versoesLista" :key="v.name" class="ed-versao"><span><b>{{ quando(v.creation) }}</b><small>{{ v.resumo }}</small></span><button class="btn sm" @click="reporVersao(v)">Repor</button></div>
          </div>
        </div>
        <button class="btn" @click="guardarComo('Email inteiro')" title="Guarda este email como modelo para as próximas campanhas">Guardar como modelo</button>
        <button class="btn" @click="fechar">Fechar</button>
        <button class="btn prim" :disabled="aGuardar" @click="guardar">{{ aGuardar ? 'A guardar…' : 'Guardar' }}</button>
      </div>
      <div class="ed" :class="{'sem-paleta': ver || !cat, 'sem-painel': ver}">
      <aside class="ed-paleta" v-if="!ver && cat">
        <h6>Secções prontas</h6>
        <template v-for="(s,i) in cat.seccoes" :key="s.nome">
          <div v-if="visiveis(s)" class="ed-peca ed-seccao" draggable="true" @dragstart="arrastar($event,'S:'+i)" @click="noFim(daSeccao(s))" :title="'Arrastar para a tela, ou clicar para pôr depois do bloco escolhido'">
            <b>{{ s.nome }}</b><small>{{ s.sub }}</small></div>
        </template>
        <template v-if="guardadas.length"><h6>Guardados</h6>
          <div v-for="(g,i) in guardadas" :key="g.name" class="ed-peca ed-seccao ed-guardado" :draggable="g.genero !== 'Email inteiro'" @dragstart="arrastar($event,'G:'+i)" @click="usarGuardado(g)" :title="g.genero === 'Email inteiro' ? 'Clicar para usar este email como base' : 'Arrastar para a tela, ou clicar para pôr depois do bloco escolhido'">
            <b>{{ g.nome }}</b><small>{{ g.genero === 'Email inteiro' ? 'Email inteiro' : g.blocos.length + (g.blocos.length === 1 ? ' bloco' : ' blocos') }}{{ g.marca ? ' · ' + g.marca : '' }}</small>
            <button class="ed-guardado-x" title="Apagar" @click.stop="apagarGuardado(g)">✕</button></div>
        </template>
        <h6>Blocos</h6>
        <div v-for="g in cat.grupos" :key="g[0]" class="ed-grupo">
          <button class="ed-grupo-t" @click="grupoAberto = grupoAberto===g[0] ? '' : g[0]">{{ g[0] }}<span>{{ grupoAberto===g[0] ? '▾' : '▸' }}</span></button>
          <div v-show="grupoAberto===g[0]" class="ed-grupo-l">
            <div v-for="t in g[1].filter(x => cat.tipos.includes(x) && (x !== 'Código HTML' || cat.equipa))" :key="t" class="ed-peca" draggable="true" @dragstart="arrastar($event,'T:'+t)" @click="noFim([novo(t)])">{{ t }}</div>
          </div>
        </div>
      </aside>
      <div class="ed-centro">
        <div class="ed-barra">
          <div class="ed-vistas"><button :class="{ativo: vista==='computador'}" @click="vista='computador'">Computador</button><button :class="{ativo: vista==='movel'}" @click="vista='movel'">Telemóvel</button><button :class="{ativo: escuro}" @click="escuro=!escuro" title="Simula o modo escuro que o Gmail (app) e o Outlook aplicam">Escuro</button></div>
          <select v-if="publicos.length" v-model="verComo" class="ed-ver-como" title="Ver o email como o vê uma pessoa de cada público"><option value="">Ver como: toda a gente</option>
            <template v-for="p in publicos" :key="p"><option :value="'dentro:' + p">Quem está em «{{ p }}»</option><option :value="'fora:' + p">Quem não está em «{{ p }}»</option></template></select>
          <button class="btn sm" :disabled="aVerificar" @click="verificar" title="Ligações, imagens sem texto alternativo, contraste, tamanho e palavras de spam">{{ aVerificar ? 'A verificar…' : verif ? 'Fechar a verificação' : 'Verificar' }}</button>
          <template v-if="!ver"><button class="btn sm" :disabled="!passos.atras" title="⌘Z" @click="desfazer">Desfazer</button><button class="btn sm" :disabled="!passos.frente" title="⇧⌘Z" @click="refazer">Refazer</button></template>
          <span class="sub" v-if="r">{{ r.kb }} KB</span>
          <span class="sub" v-if="aDesenhar">A desenhar…</span>
          <span class="sub ed-ro" v-if="ro">Só leitura — a campanha já não está em rascunho.</span>
          <button v-if="!ro && !aEditar" class="btn prim ed-editar" :disabled="aAbrir" @click="editar">{{ aAbrir ? 'A abrir…' : '✎ Editar a mensagem' }}</button>
        </div>
        <div v-if="!ver && r && r.escondidos && r.escondidos.length" class="ed-escondidos"><span class="sub">Não aparecem no email (falta preencher):</span>
          <button v-for="i in r.escondidos.filter(i => blocos()[i])" :key="i" class="reg-chip" :class="{ativo: sel===i}" @click="sel = i">{{ blocos()[i].tipo }} · bloco {{ i + 1 }}</button></div>
        <div v-if="verif" :class="['ed-verif', !verif.length ? 'ok' : verif.some((v) => v.nivel === 'erro') ? 'erro' : 'aviso']"><b v-if="!verif.length">✓ Está tudo bem: ligações a abrir, imagens descritas, contraste, tamanho, assunto e sem palavras de spam.</b>
          <div v-for="(v,i) in verif" :key="i" :class="['ed-verif-l', v.nivel]">{{ v.nivel === 'erro' ? '✕' : '•' }} {{ v.texto }}</div></div>
        <div v-if="r && r.avisos && r.avisos.length" class="ed-avisos"><div v-for="a in r.avisos" :key="a" class="aviso">{{ a }}</div></div>
        <div class="ed-tela" :class="vista">
          <iframe ref="ifr" class="ed-ifr" @load="preparar" title="O email"></iframe>
          <div v-if="!r" class="carregar">A desenhar o email…</div>
        </div>
      </div>
      <aside class="ed-painel" v-if="!ver">
        <template v-if="bloco">
          <header><b v-if="!sub">{{ bloco.tipo }}</b><b v-else><button class="ed-migalha" @click="voltarAoBloco" title="Voltar às opções do bloco">← {{ bloco.tipo }}</button> › {{ nomeBotao(sub) }}</b><span class="sub">bloco {{ sel + 1 }} de {{ blocos().length }}</span></header>
          <div class="ed-accoes" v-if="sub"></div>
          <div class="ed-accoes" v-else-if="!fixo(bloco)"><button class="btn sm" @click="subir(sel)" :disabled="sel===0">↑ Subir</button><button class="btn sm" @click="descer(sel)" :disabled="sel===blocos().length-1">↓ Descer</button><button class="btn sm" @click="duplicar(sel)">⧉ Duplicar</button><button class="btn sm" @click="apagar(sel)">✕ Apagar</button><button class="btn sm" @click="guardarComo('Secção')" title="Fica na paleta, em «Guardados», para outras campanhas">☆ Guardar como secção</button><button class="btn sm" :disabled="aReescrever" @click="reescrever" title="A IA reescreve os textos deste bloco (gasta créditos de IA da conta)">{{ aReescrever ? 'A reescrever…' : '✨ Reescrever com IA' }}</button></div>
          <div class="ed-accoes" v-else><span class="sub" style="font-size:12px">Está sempre no email; só se troca o desenho.</span><button class="btn sm" @click="apagar(sel)">Repor o de origem</button></div>
          <div class="ed-abas" role="tablist"><button role="tab" :class="{ativo: aba==='conteudo'}" @click="aba='conteudo'">Conteúdo</button><button role="tab" :class="{ativo: aba==='estilo'}" @click="aba='estilo'">Estilo</button><button v-if="!sub" role="tab" :class="{ativo: aba==='avancado'}" @click="aba='avancado'">Avançado</button></div>
          <template v-if="!sub && aba==='conteudo'"><button v-for="q in botoesDoBloco" :key="q" class="ed-botao-ir" @click="abrirBotao(q)"><span><small>{{ nomeBotao(q) }}</small>{{ bloco[q===2 ? 'botao_texto_2' : 'botao_texto'] || '(sem texto)' }}</span><b>Editar ›</b></button></template>
          <p v-if="sub && bloco.tipo==='Dois botões' && aba==='estilo'" class="sub ed-nota">O tamanho, os cantos e a largura valem para os dois botões.</p>
          <template v-for="(c, ci) in campos" :key="c.campo">
            <h6 v-if="novoGrupo(ci) && campos.length > 1 && !sub && !['Conteúdo','Estilo'].includes(c.grupo)" class="ed-grupo-campos">{{ c.grupo }}</h6>
            <div class="erp-campo" v-if="c.campo==='produtos_ids'">
              <label>Produtos escolhidos</label>
              <div v-for="p in escolhidos" :key="p.id" class="ed-prod"><img :src="p.imagem" alt=""><span>{{ p.nome }}<small>{{ p.preco }}<s v-if="p.preco_antigo"> {{ p.preco_antigo }}</s></small></span><button class="btn sm" title="Tirar" @click="tirar(p)">✕</button></div>
              <div v-if="!escolhidos.length" class="sub" style="font-size:12px;margin-bottom:6px">Nenhum ainda. Procure na loja e junte.</div>
              <input v-model="procura" @input="procurar" placeholder="Procurar por nome ou referência">
              <div class="ed-achados"><div v-if="aProcurar" class="sub">A procurar…</div>
                <div v-for="p in achados" :key="p.id" class="ed-prod" @click="juntar(p)"><img :src="p.imagem" alt=""><span>{{ p.nome }}<small>{{ p.preco }}<s v-if="p.preco_antigo"> {{ p.preco_antigo }}</s></small></span><b>+</b></div>
                <div v-if="!aProcurar && !achados.length" class="sub">Nada encontrado (só aparecem produtos em stock ou sob encomenda).</div></div>
            </div>
            <div class="erp-campo" v-else-if="c.campo==='produtos_categoria'">
              <label>{{ rotulo(c) }}</label>
              <select v-if="cats.length" v-model="bloco.produtos_categoria" @change="mudou"><option value="">— escolher —</option><option v-for="x in cats" :key="x.id" :value="String(x.id)">{{ x.nome }} ({{ x.n }})</option></select>
              <input v-else v-model="bloco.produtos_categoria" @input="mexeu" placeholder="Número da categoria">
            </div>
            <div class="erp-campo" v-else-if="c.campo==='mostrar_a'">
              <label>{{ rotulo(c) }}</label>
              <select v-model="bloco.mostrar_a" @change="mudou"><option value="">Toda a gente</option><option v-for="x in (cat.segmentos || [])" :key="x" :value="x">{{ x }}</option></select>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Link' && c.campo==='loja'">
              <label>{{ rotulo(c) }}</label>
              <select v-model="bloco.loja" @change="mudou"><option value="">A da marca da campanha</option><option v-for="l in cat.lojas" :key="l.name" :value="l.name">{{ l.nome || l.name }}</option></select>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Select'">
              <label>{{ rotulo(c) }}</label>
              <select :value="bloco[c.campo] || opcoes(c)[0]" @change="bloco[c.campo] = $event.target.value; mudou()"><option v-for="o in opcoes(c)" :key="o" :value="o">{{ o || (['espaco_cima','espaco_baixo'].includes(c.campo) || /^bt/.test(c.campo) ? 'Como está' : c.campo==='esconder_em' ? 'Nunca' : '—') }}</option></select>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Color'">
              <label>{{ rotulo(c) }}</label>
              <div class="ed-cor"><input type="color" :value="bloco[c.campo] || '#ffffff'" @input="bloco[c.campo] = $event.target.value; mexeu()">
                <input v-model="bloco[c.campo]" @input="mexeu" placeholder="Como está (ex.: #012270)">
                <button v-if="bloco[c.campo]" class="btn sm" title="Tirar a cor" @click="bloco[c.campo] = ''; mudou()">✕</button></div>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Attach Image'">
              <label>{{ rotulo(c) }}</label>
              <div class="ed-imagem"><img v-if="bloco[c.campo]" :src="bloco[c.campo]" alt=""><input v-model="bloco[c.campo]" @input="mexeu" placeholder="Endereço da imagem">
                <label class="btn sm">{{ aCarregar===c.campo ? 'A carregar…' : 'Carregar' }}<input type="file" accept="image/*" hidden @change="carregarImagem(c,$event)"></label></div>
            </div>
            <div class="erp-campo" v-else-if="['Small Text','Text','Long Text'].includes(c.tipo)">
              <label>{{ rotulo(c) }}</label><textarea v-model="bloco[c.campo]" rows="4" @input="mexeu"></textarea>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Int'">
              <label>{{ rotulo(c) }}</label><input type="number" min="1" :max="c.campo==='maximo' ? cat.maximo_produtos : null" v-model.number="bloco[c.campo]" @input="mexeu">
            </div>
            <div class="erp-campo" v-else>
              <label>{{ rotulo(c) }}</label><input v-model="bloco[c.campo]" @input="mexeu">
            </div>
            <small v-if="c.descricao" class="sub ed-desc">{{ c.descricao }}</small>
          </template>
          <p v-if="daLoja" class="sub ed-nota">Os produtos vêm da loja na hora: só os publicados e em stock ou sob encomenda, com as imagens e os preços da loja. O preço confirma-se ao aprovar e outra vez antes de sair.</p>
          <p v-if="['Vantagens em colunas','Números','Lista de artigos','Evento'].includes(bloco.tipo)" class="sub ed-nota">O conteúdo deste bloco vem dos campos da campanha («A mensagem»).</p>
        </template>
        <div v-else class="ed-dica"><b>Como se monta</b><p>Arraste uma secção ou um bloco da esquerda para a tela, ou clique nele para o pôr a seguir ao escolhido.</p><p>Clique num bloco da tela para o editar aqui. ⠿ arrasta, ⧉ duplica, ✕ apaga.</p><p><b>Duplo clique num texto</b> para escrever no próprio email; nos textos há negrito, itálico e ligação. <code v-pre>{{nome|Cliente}}</code> põe o nome da pessoa (ou «Cliente» se não houver).</p><p>O cabeçalho e o rodapé legal são da marca e estão sempre lá: clique neles para trocar o desenho.</p><p>Como no Elementor, cada bloco tem três separadores: <b>Conteúdo</b> (textos, imagens, ligações), <b>Estilo</b> (desenho, fundo, cores) e <b>Avançado</b> (espaços, esconder, quem vê).</p><p><b>Clique num botão</b> da tela para o editar à parte: texto e ligação, desenho, cor, cor do texto, tamanho, cantos e largura.</p><p>No fim, «Guardar» (em cima, à direita).</p></div>
      </aside>
      </div>
    </div>`,
  };
}
