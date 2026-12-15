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
.ob-el{cursor:pointer}
.ob:hover .ob-el{outline:1px dashed rgba(37,99,235,.7);outline-offset:3px}
.ob-el.sel-sub{outline:2px solid #2563eb!important;outline-offset:3px;box-shadow:none}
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

// 14-12-2026: escolher uma cor como no Elementor — as cores da marca (vindas do portal, Identidade(s) de Marca) em
// amostras, «+» para juntar outra, e o valor que está agora no email (nunca «como está»).
const igualCor = (a, b) => String(a || "").toLowerCase() === String(b || "").toLowerCase();
const CorEscolha = {
  props: ["valor", "atual", "paleta"],
  emits: ["escolher"],
  computed: {
    efectiva() { return this.valor || this.atual || ""; },
    nome() { const p = (this.paleta || []).find((x) => igualCor(x.cor, this.efectiva)); return p ? p.nome : this.valor ? "cor própria" : this.efectiva ? "a do desenho" : "sem cor"; },
  },
  methods: { igualCor },
  template: `<div class="ed-cores">
      <button v-for="p in paleta" :key="p.cor" type="button" class="ed-amostra" :class="{ativa: igualCor(efectiva, p.cor)}" :style="{background: p.cor}" :title="p.nome + ' · ' + p.cor" :aria-label="p.nome + ' ' + p.cor" @click="$emit('escolher', p.cor)"></button>
      <label class="ed-amostra ed-mais" title="Juntar outra cor">+<input type="color" :value="efectiva || '#000000'" @change="$emit('escolher', $event.target.value.toUpperCase(), true)"></label>
    </div>
    <div class="ed-cor-atual"><i :style="{background: efectiva || 'transparent'}"></i><span>{{ efectiva || '—' }}</span><small>{{ nome }}</small><button v-if="valor" type="button" class="ed-repor" title="Voltar à cor do desenho" @click="$emit('escolher', null)">↺ Repor</button></div>`,
};

// 14-12-2026: número com − e + próprios (as setas do navegador não davam passos fiáveis no painel); escreve-se também à mão.
const NumPasso = {
  props: ["valor", "min", "max", "passo", "unidade"],
  emits: ["mudar"],
  methods: {
    limpo(v) { const n = Math.round(v * 10) / 10; return Math.min(+this.max, Math.max(+this.min, n)); },
    somar(d) { const b = this.valor === "" || this.valor === null || this.valor === undefined || isNaN(+this.valor) ? 0 : +this.valor; this.$emit("mudar", this.limpo(b + d * (+this.passo || 1))); },
    escrito(e) { const t = String(e.target.value).replace(",", ".").trim(); if (t === "") { this.$emit("mudar", null); return; } const n = parseFloat(t); if (isNaN(n)) { e.target.value = this.valor ?? ""; return; } this.$emit("mudar", this.limpo(n)); },
  },
  template: `<div class="ed-num"><div class="ed-passo"><button type="button" aria-label="Menos" @click="somar(-1)">−</button><input type="text" inputmode="decimal" :value="valor ?? ''" @change="escrito" @keydown.up.prevent="somar(1)" @keydown.down.prevent="somar(-1)"><button type="button" aria-label="Mais" @click="somar(1)">+</button></div><span>{{ unidade }}</span><slot></slot></div>`,
};

export function criarMktEditor({ api, toast, carregarFicheiro }) {
  const ed = (m, a = {}, post = false) => api("orbit.marketing.editor." + m, a, post);
  const lp = (m, a = {}) => api("orbit.marketing.loja_produtos." + m, a);

  return {
    components: { CorEscolha, NumPasso },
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
        sub.value = null; aba.value = "conteudo"; sel.value = k; marcarSel();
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
      // 14-12-2026: escolher um bloco na lista do topo leva a tela até ele (fica com a borda azul, como na tela)
      const irPara = (i) => { sel.value = i; sub.value = null; nextTick(() => { const el = obs().find((e) => +e.dataset.n === i); if (el) el.scrollIntoView({ block: "center", behavior: "smooth" }); }); };
      const marcarSel = () => {
        obs().forEach((el) => el.classList.toggle("sel", +el.dataset.n === sel.value && !sub.value));
        (doc()?.querySelectorAll(".ob-el") || []).forEach((a) => a.classList.toggle("sel-sub", +a.dataset.n === sel.value && a.dataset.el === sub.value));
      };

      // ── F3: escrever no próprio email (duplo clique num texto da tela) ─────────────────────────────────────
      // Os títulos e botões ficam texto simples; os textos (texto, texto_2) aceitam negrito, itálico e ligação
      // (D5 = a). O servidor limpa tudo ao desenhar (orbit/marketing/rico.py), por isso aqui basta arrumar.
      const RICOS = ["texto", "texto_2"];
      const COM_QUEBRA = ["rotulo", "titulo", "subtitulo", "titulo_2"];   // 15-12-2026: títulos com Enter = mudar de linha (modelos.CAMPOS_COM_QUEBRA)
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
        let valor = RICOS.includes(campo) ? paraTexto(e.sp)
          : COM_QUEBRA.includes(campo) ? e.sp.innerText.replace(/[ \t\u00a0]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{2,}/g, "\n").trim()
          : e.sp.innerText.replace(/\s+/g, " ").trim();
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
          else if (ev.key === "Enter" && COM_QUEBRA.includes(campo)) { ev.preventDefault(); d.execCommand("insertLineBreak"); }   // 15-12-2026: quebra de linha escolhida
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
            el.querySelectorAll("[data-campo]").forEach((sp) => {
              const [nn, campo] = sp.dataset.campo.split(":"); if (+nn !== n || !ELEMENTOS.includes(campo)) return;
              const alvo = ehBotao(campo) ? (sp.closest("a") || sp) : sp;
              alvo.classList.add("ob-el"); alvo.dataset.el = campo; alvo.dataset.n = n;
              alvo.title = "Clique para editar este elemento; duplo clique para escrever aqui";
              alvo.addEventListener("click", (e) => {
                if (sp.isContentEditable) return;
                e.preventDefault(); e.stopPropagation();
                pelaTela = sel.value !== n; sel.value = n; abrirElemento(campo);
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
        marcarSel(); altura(); sublinhar(); medir(); medirFixo();
      };
      watch(() => r.value && r.value.html, async (h) => { if (!h) return; await nextTick(); if (ifr.value) { aEscrever = null; ifr.value.srcdoc = h; } });
      watch(vista, altura);

      // arrastar da paleta (fora da tela)
      const arrastar = (e, v) => { e.dataTransfer.setData("text/plain", v); e.dataTransfer.effectAllowed = "copy"; };

      // ── painel do bloco escolhido ─────────────────────────────────────────────
      const bloco = computed(() => (sel.value !== null ? blocos()[sel.value] : null));
      // 14-12-2026: o painel à maneira do Elementor — o bloco tem Conteúdo / Estilo / Avançado, e cada elemento dele
      // (sobretítulo, título, subtítulo, texto, botão) escolhe-se na tela ou na lista «Elementos» e tem o seu próprio
      // painel: Conteúdo (texto, ligação) e Estilo (letra, cor, tamanho…; nos botões também cantos e largura).
      // O estilo fica no campo `estilos` do bloco (JSON por elemento; orbit/marketing/modelos.py::_estilos).
      const aba = ref("conteudo");     // conteudo | estilo | avancado
      const sub = ref(null);           // null = o bloco; senão o elemento («titulo», «texto», «botao_texto»…)
      let pelaTela = false;
      watch(sel, () => { aba.value = "conteudo"; if (!pelaTela) sub.value = null; pelaTela = false; nextTick(marcarSel); });   // 14-12-2026: a borda azul também quando se escolhe fora da tela (lista do topo, subir, descer)
      const AVANCADO = ["espaco_cima", "espaco_baixo", "esconder_em", "mostrar_a", "mostrar_modo"];
      const TEXTOS_EL = ["rotulo", "titulo", "subtitulo", "texto", "titulo_2", "texto_2"];
      const BOTOES_EL = ["botao_texto", "botao_texto_2"];
      const ELEMENTOS = [...TEXTOS_EL, ...BOTOES_EL];
      const LIGACAO_DO = { botao_texto: "url", botao_texto_2: "url_2" };
      const LIGACAO_SO_DO_BOTAO = ["Botão", "Dois botões", "Imagem com título", "Faixa de chamada", "Imagem e texto"];
      const ehBotao = (k) => BOTOES_EL.includes(k);
      const ehLigacao = (k) => k === "botao_texto" && bloco.value?.tipo === "Imagem e texto";
      const camposBase = computed(() => {
        const b = bloco.value; if (!b || !cat.value) return [];
        return cat.value.campos.filter((c) => (c.tipos ? c.tipos.includes(b.tipo) : c.condicao ? avaliarNoBloco(c.condicao, b) : true));
      });
      const elementosDoBloco = computed(() => { const n = new Set(camposBase.value.map((c) => c.campo)); return ELEMENTOS.filter((k) => n.has(k)); });
      const nomeElemento = (k) => {
        const t = bloco.value?.tipo;
        if (k === "botao_texto") return t === "Dois botões" ? "1.º botão" : t === "Imagem e texto" ? "Ligação" : "Botão";
        if (k === "botao_texto_2") return "2.º botão";
        return (camposBase.value.find((c) => c.campo === k) || {}).rotulo || k;
      };
      const abrirElemento = (k) => { sub.value = k; aba.value = "conteudo"; nextTick(() => { marcarSel(); medir(); }); };
      const voltarAoBloco = () => { sub.value = null; aba.value = "conteudo"; nextTick(marcarSel); };
      const abaDe = (c) => (AVANCADO.includes(c.campo) ? "avancado" : c.grupo === "Estilo" ? "estilo" : "conteudo");
      const rotulo = (c) => c.rotulo;
      const campos = computed(() => {
        const b = bloco.value; if (!b || sub.value) return [];
        const fora = new Set(elementosDoBloco.value);
        if (elementosDoBloco.value.some(ehBotao)) fora.add("url_2");
        if (LIGACAO_SO_DO_BOTAO.includes(b.tipo)) fora.add("url");
        fora.add("cor_botao");                                   // passou à cor do próprio botão
        if (b.tipo === "Botão") fora.add("variante");            // cheio/contorno/toda a largura: agora no botão
        return camposBase.value.filter((c) => !fora.has(c.campo) && abaDe(c) === aba.value);
      });

      // o estilo de cada elemento
      const lerEst = (b) => { try { const e = typeof b?.estilos === "string" ? JSON.parse(b.estilos || "{}") : (b?.estilos || {}); return e && typeof e === "object" ? e : {}; } catch (e) { return {}; } };
      const est = computed(() => (bloco.value && sub.value ? lerEst(bloco.value)[sub.value] || {} : {}));
      const porEst = (prop, valor, aEscrever = false) => {
        const b = bloco.value, k = sub.value; if (!b || !k) return;
        const e = lerEst(b); const x = { ...(e[k] || {}) };
        if (valor === null || valor === "" || valor === undefined) delete x[prop]; else x[prop] = valor;
        if (Object.keys(x).length) e[k] = x; else delete e[k];
        b.estilos = Object.keys(e).length ? JSON.stringify(e) : "";
        aEscrever ? mexeu() : mudou();
      };
      // cabeçalho e rodapé (14-12-2026): logótipo e cores no mesmo campo `estilos`, por chave («logo», «ligacoes», «texto»)
      const estK = (k) => (bloco.value ? lerEst(bloco.value)[k] || {} : {});
      const porEstK = (k, prop, valor) => {
        const b = bloco.value; if (!b) return;
        const e = lerEst(b); const x = { ...(e[k] || {}) };
        if (valor === null || valor === "" || valor === undefined) delete x[prop]; else x[prop] = valor;
        if (Object.keys(x).length) e[k] = x; else delete e[k];
        b.estilos = Object.keys(e).length ? JSON.stringify(e) : ""; mudou();
      };
      const medidoFixo = ref({});
      const medirFixo = () => {
        const d = doc(), n = sel.value, b = bloco.value;
        if (!d || n === null || !fixo(b)) { medidoFixo.value = {}; return; }
        const els = [...d.querySelectorAll(`.ob-${n}`)]; if (!els.length) { medidoFixo.value = {}; return; }   // o cabeçalho tem duas partes (filete e logótipo)
        const todos = (q) => els.flatMap((e) => [...e.querySelectorAll(q)]);
        const img = todos("img")[0], a = todos("a").find((x) => x.textContent.trim() && !/Deixar de receber/.test(x.textContent));
        const t = todos("div").find((x) => !x.children.length && /[@·]|\d{3}/.test(x.textContent));
        medidoFixo.value = { logo: img ? +(img.getAttribute("width") || img.width) || null : null, lig: a ? hexDe(d.defaultView.getComputedStyle(a).color) : "", txt: t ? hexDe(d.defaultView.getComputedStyle(t).color) : "" };
      };
      const valFixo = (k, prop) => estK(k)[prop] || (k === "logo" ? medidoFixo.value.logo : "");
      // o que está agora no email (lido na tela), para cada opção mostrar o valor verdadeiro
      const medido = ref({});
      const hexDe = (c) => { const m = String(c || "").match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?/); if (!m || (m[4] !== undefined && +m[4] === 0)) return ""; return "#" + [m[1], m[2], m[3]].map((x) => (+x).toString(16).padStart(2, "0")).join("").toUpperCase(); };
      const medir = () => {
        const d = doc(), k = sub.value, n = sel.value;
        if (!d || !k || n === null) { medido.value = {}; return; }
        const sp = d.querySelector(`[data-campo="${n}:${k}"]`) || d.querySelector(`[data-campo="${n}:${k}:0"]`);
        if (!sp) { medido.value = {}; return; }
        const a = ehBotao(k) ? sp.closest("a") || sp : sp;
        const cs = d.defaultView.getComputedStyle(a), cl = d.defaultView.getComputedStyle(sp);
        const px = Math.round(parseFloat(cl.fontSize) || 0), raio = parseFloat(cs.borderTopLeftRadius) || 0, tb = a.closest("table");
        medido.value = {
          cor: ehBotao(k) && !ehLigacao(k) ? hexDe(cs.backgroundColor) || hexDe(cs.borderTopColor) : hexDe(cl.color),
          cor_texto: hexDe(cl.color), tamanho: px, fonte: cl.fontFamily.split(",")[0].replace(/['"]/g, "").trim(),
          peso: +cl.fontWeight >= 600 ? "Negrito" : "Normal", italico: cl.fontStyle === "italic" ? 1 : 0,
          tamanho_botao: px <= 14 ? "Pequeno" : px >= 18 ? "Grande" : "Médio",
          espacamento: cl.letterSpacing === "normal" ? 0 : Math.round((parseFloat(cl.letterSpacing) || 0) * 10) / 10,
          cantos: raio >= 100 ? "Pílula" : raio <= 1 ? "Retos" : "Arredondados",
          largura: tb && (tb.getAttribute("width") === "100%" || tb.style.width === "100%") ? "Toda a largura" : "Automática",
        };
      };
      const val = (prop) => { const v = est.value[prop]; return v !== undefined && v !== "" ? v : medido.value[prop === "tamanho" && ehBotao(sub.value) ? "tamanho_botao" : prop]; };
      const coresNovas = ref([]);
      const paleta = computed(() => {
        const l = [...((r.value && r.value.paleta) || [])];
        const junta = (cor, nome) => { if (cor && /^#[0-9a-f]{6}$/i.test(cor) && !l.some((x) => igualCor(x.cor, cor))) l.push({ nome, cor: cor.toUpperCase() }); };
        blocos().forEach((b) => { Object.values(lerEst(b)).forEach((e) => { junta(e.cor, "usada nesta mensagem"); junta(e.cor_texto, "usada nesta mensagem"); }); junta(b.cor_fundo, "usada nesta mensagem"); });
        coresNovas.value.forEach((c) => junta(c, "cor própria"));
        return l;
      });
      const coresNovasJuntar = (c) => { coresNovas.value = [...coresNovas.value, c]; };
      const escolherCor = (prop, cor, nova) => { if (nova && cor) coresNovasJuntar(cor); porEst(prop, cor); };
      const fontesOpcoes = computed(() => {
        const f = (r.value && r.value.fontes) || {}, l = [];
        if (f.titulos) l.push({ v: f.titulos, l: `${f.titulos} — títulos da marca` });
        if (f.texto && f.texto !== f.titulos) l.push({ v: f.texto, l: `${f.texto} — texto da marca` });
        (f.seguras || []).forEach((x) => l.push({ v: x, l: x }));
        const agora = val("fonte"); if (agora && !l.some((x) => x.v === agora)) l.unshift({ v: agora, l: `${agora} — a de agora` });
        return l;
      });
      watch(sub, () => nextTick(medir));
      watch(sel, () => nextTick(medirFixo));

      // as opções de um Select que valem para este bloco: o «Desenho» do tipo e, nos blocos com cartões, só os fundos claros
      const opcoes = (c) => {
        const b = bloco.value;
        if (c.campo === "variante") return (cat.value?.variantes || {})[b.tipo] || c.opcoes;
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
        try {
          await props.gravar(); fotoEntrada = foto(); versoesAbertas.value = false;
          // 14-12-2026 (pedido da Inês): guardar volta à ficha da campanha
          aEditar.value = false; sel.value = null; document.body.style.overflow = ""; desenhar(0);
        } finally { aGuardar.value = false; }
      };
      const fechar = () => {
        if (aEscrever) fecharEscrita(true);
        if (foto() !== fotoEntrada && !confirm("Há alterações por guardar. Fechar e deitá-las fora?")) return;
        if (foto() !== fotoEntrada) props.doc.blocos = JSON.parse(fotoEntrada);
        aEditar.value = false; sel.value = null; document.body.style.overflow = ""; desenhar(0);
      };
      // 14-12-2026: «Ver na caixa de correio» — o email dentro de uma caixa de entrada (computador e telemóvel),
      // com o remetente, o assunto e o pré-cabeçalho da campanha, para se ver como chega a quem o recebe
      const caixa = ref(false), caixaVista = ref("computador"), ifrCaixa = ref([]);
      const remetenteNome = computed(() => (r.value && r.value.remetente_nome) || props.doc.marca || "A sua marca");
      const remetenteEmail = computed(() => props.doc.remetente || (r.value && r.value.remetente_email) || "");
      const inicial = computed(() => (remetenteNome.value || "?").trim().charAt(0).toUpperCase());
      const corMarca = computed(() => ((r.value && r.value.paleta) || [])[0]?.cor || "#22303d");
      const quandoSai = computed(() => {
        const v = props.doc.agendar_para; if (!v) return "agora";
        const d = new Date(String(v).replace(" ", "T")); if (isNaN(d)) return v;
        return d.toLocaleDateString("pt-PT", { day: "numeric", month: "short" }) + ", " + d.toLocaleTimeString("pt-PT", { hour: "2-digit", minute: "2-digit" });
      });
      const ajustarCaixa = (ev) => {
        const f = ev.target;
        try {
          const d = f.contentDocument, medirA = () => { f.style.height = "10px"; f.style.height = d.documentElement.scrollHeight + "px"; };
          medirA(); d.querySelectorAll("img").forEach((i) => { if (!i.complete) i.addEventListener("load", medirA, { once: true }); });
        } catch (e) { /* sem acesso */ }
      };
      const assuntoVisto = computed(() => (r.value && r.value.assunto) || props.doc.linha_assunto || "(sem assunto)");
      // sem pré-cabeçalho, o programa de correio mostra o princípio do texto do email
      const preVisto = computed(() => {
        if (props.doc.pre_cabecalho) return props.doc.pre_cabecalho;
        try { const d = new DOMParser().parseFromString((r.value && r.value.html) || "", "text/html"); d.querySelectorAll("style,script,title").forEach((x) => x.remove()); return (d.body.textContent || "").replace(/[\s\u00a0\u200c\u034f]+/g, " ").trim().slice(0, 140); } catch (e) { return ""; }
      });
      const abrirCaixa = () => { if (aEscrever) fecharEscrita(true); caixa.value = true; };
      const fecharCaixa = () => { caixa.value = false; };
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
      return { COM_QUEBRA, irPara, estK, porEstK, medidoFixo, valFixo, caixa, caixaVista, abrirCaixa, assuntoVisto, preVisto, fecharCaixa, ifrCaixa, ajustarCaixa, remetenteNome, remetenteEmail, quandoSai, inicial, corMarca, aba, sub, elementosDoBloco, nomeElemento, abrirElemento, voltarAoBloco, rotulo, ehBotao, ehLigacao, LIGACAO_DO, coresNovasJuntar, est, val, porEst, paleta, escolherCor, fontesOpcoes, medido, aEditar, ver, editar, guardar, fechar, aAbrir, aGuardar, porGuardar, fixo, fixar, opcoes, novoGrupo, cat, ifr, r, aDesenhar, sel, vista, grupoAberto, passos, bloco, campos, daLoja, aCarregar, cats, procura, achados, escolhidos, aProcurar,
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
      <div v-if="caixa" class="cx-fundo" @click.self="fecharCaixa" @keydown.esc="fecharCaixa">
        <div class="cx" role="dialog" aria-label="O email na caixa de correio">
          <div class="cx-topo"><b>Como chega à caixa de correio</b>
            <div class="ed-vistas"><button :class="{ativo: caixaVista==='computador'}" @click="caixaVista='computador'">Computador</button><button :class="{ativo: caixaVista==='movel'}" @click="caixaVista='movel'">Telemóvel</button></div>
            <span class="ed-topo-esp"></span><span class="sub" v-if="!doc.linha_assunto">Falta a linha de assunto na campanha.</span><button class="btn" @click="fecharCaixa">Fechar</button></div>
          <div v-if="caixaVista==='computador'" class="cx-janela">
            <div class="cx-barra"><i></i><i></i><i></i><span>Caixa de entrada</span></div>
            <div class="cx-corpo">
              <div class="cx-lista"><div class="cx-linha ativa"><span class="cx-av" :style="{background: corMarca}">{{ inicial }}</span><div><span class="cx-hora">{{ quandoSai }}</span><b>{{ remetenteNome }}</b><div class="cx-ass">{{ assuntoVisto }}</div><div class="cx-pre">{{ preVisto }}</div></div></div>
            <div class="cx-linha falsa" v-for="i in 5" :key="i"><span class="cx-av"></span><div><i style="width:42%"></i><i style="width:84%"></i><i style="width:64%"></i></div></div></div>
              <div class="cx-leitura"><h2>{{ assuntoVisto }}</h2><div class="cx-de"><span class="cx-av" :style="{background: corMarca}">{{ inicial }}</span><div><b>{{ remetenteNome }}</b> <small v-if="remetenteEmail">&lt;{{ remetenteEmail }}&gt;</small><div class="cx-para">para mim · {{ quandoSai }}</div></div></div>
                <iframe class="cx-ifr" :srcdoc="r ? r.html : ''" @load="ajustarCaixa" title="O email aberto"></iframe></div>
            </div>
          </div>
          <div v-else class="cx-movel">
            <figure class="cx-tel"><div class="cx-tel-ecra"><div class="cx-tel-topo"><span>9:41</span><span>●●● ▮</span></div><div class="cx-tel-cab">Recebidos</div><div class="cx-linha ativa"><span class="cx-av" :style="{background: corMarca}">{{ inicial }}</span><div><span class="cx-hora">{{ quandoSai }}</span><b>{{ remetenteNome }}</b><div class="cx-ass">{{ assuntoVisto }}</div><div class="cx-pre">{{ preVisto }}</div></div></div>
            <div class="cx-linha falsa" v-for="i in 5" :key="i"><span class="cx-av"></span><div><i style="width:42%"></i><i style="width:84%"></i><i style="width:64%"></i></div></div></div><figcaption class="sub">Na caixa de entrada</figcaption></figure>
            <figure class="cx-tel"><div class="cx-tel-ecra"><div class="cx-tel-topo"><span>9:41</span><span>●●● ▮</span></div><div class="cx-tel-cab voltar">‹ Recebidos</div>
              <div class="cx-tel-msg"><h3>{{ assuntoVisto }}</h3><div class="cx-de"><span class="cx-av" :style="{background: corMarca}">{{ inicial }}</span><div><b>{{ remetenteNome }}</b> <small v-if="remetenteEmail">&lt;{{ remetenteEmail }}&gt;</small><div class="cx-para">para mim · {{ quandoSai }}</div></div></div><iframe class="cx-ifr" :srcdoc="r ? r.html : ''" @load="ajustarCaixa" title="O email aberto no telemóvel"></iframe></div></div><figcaption class="sub">Aberto</figcaption></figure>
          </div>
        </div>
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
          <button class="btn sm" :disabled="!r" @click="abrirCaixa" title="O email dentro de uma caixa de correio, no computador e no telemóvel, com o remetente e o assunto">✉ Ver na caixa de correio</button>
          <button class="btn sm" :disabled="aVerificar" @click="verificar" title="Ligações, imagens sem texto alternativo, contraste, tamanho e palavras de spam">{{ aVerificar ? 'A verificar…' : verif ? 'Fechar a verificação' : 'Verificar' }}</button>
          <template v-if="!ver"><button class="btn sm" :disabled="!passos.atras" title="⌘Z" @click="desfazer">Desfazer</button><button class="btn sm" :disabled="!passos.frente" title="⇧⌘Z" @click="refazer">Refazer</button></template>
          <span class="sub" v-if="r">{{ r.kb }} KB</span>
          <span class="sub" v-if="aDesenhar">A desenhar…</span>
          <span class="sub ed-ro" v-if="ro">Só leitura — a campanha já não está em rascunho.</span>
          <button v-if="!ro && !aEditar" class="btn prim ed-editar" :disabled="aAbrir" @click="editar">{{ aAbrir ? 'A abrir…' : '✎ Editar a mensagem' }}</button>
        </div>
        <div v-if="!ver && r && r.escondidos && r.escondidos.length" class="ed-escondidos"><span class="sub">Não aparecem no email (falta preencher):</span>
          <button v-for="i in r.escondidos.filter(i => blocos()[i])" :key="i" class="reg-chip" :class="{ativo: sel===i}" @click="irPara(i)">{{ blocos()[i].tipo }} · bloco {{ i + 1 }}</button></div>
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
          <header><b v-if="!sub">{{ bloco.tipo }}</b><b v-else><button class="ed-migalha" @click="voltarAoBloco" title="Voltar às opções do bloco">← {{ bloco.tipo }}</button> › {{ nomeElemento(sub) }}</b><span class="sub">bloco {{ sel + 1 }} de {{ blocos().length }}</span></header>
          <div class="ed-accoes" v-if="sub"></div>
          <div class="ed-accoes" v-else-if="!fixo(bloco)"><button class="btn sm" @click="subir(sel)" :disabled="sel===0">↑ Subir</button><button class="btn sm" @click="descer(sel)" :disabled="sel===blocos().length-1">↓ Descer</button><button class="btn sm" @click="duplicar(sel)">⧉ Duplicar</button><button class="btn sm" @click="apagar(sel)">✕ Apagar</button><button class="btn sm" @click="guardarComo('Secção')" title="Fica na paleta, em «Guardados», para outras campanhas">☆ Guardar como secção</button><button class="btn sm" :disabled="aReescrever" @click="reescrever" title="A IA reescreve os textos deste bloco (gasta créditos de IA da conta)">{{ aReescrever ? 'A reescrever…' : '✨ Reescrever com IA' }}</button></div>
          <div class="ed-accoes" v-else><span class="sub" style="font-size:12px">Está sempre no email; muda-se o aspecto.</span><button class="btn sm" @click="apagar(sel)">Repor o de origem</button></div>
          <div class="ed-abas" role="tablist"><button role="tab" :class="{ativo: aba==='conteudo'}" @click="aba='conteudo'">Conteúdo</button><button role="tab" :class="{ativo: aba==='estilo'}" @click="aba='estilo'">Estilo</button><button v-if="!sub" role="tab" :class="{ativo: aba==='avancado'}" @click="aba='avancado'">Avançado</button></div>
          <template v-if="!sub && aba==='conteudo' && elementosDoBloco.length"><h6 class="ed-grupo-campos">Elementos</h6>
            <button v-for="k in elementosDoBloco" :key="k" class="ed-botao-ir" @click="abrirElemento(k)"><span><small>{{ nomeElemento(k) }}</small>{{ bloco[k] ? String(bloco[k]).split('\\n')[0] : '(vazio)' }}</span><b>Editar ›</b></button>
            <h6 v-if="campos.length" class="ed-grupo-campos">Bloco</h6></template>
          <template v-if="sub && aba==='conteudo'">
            <div class="erp-campo"><label>{{ ehBotao(sub) ? 'Texto do botão' : 'Texto' }}</label>
              <textarea v-if="['texto','texto_2'].includes(sub)" v-model="bloco[sub]" rows="6" @input="mexeu"></textarea>
              <textarea v-else-if="COM_QUEBRA.includes(sub)" v-model="bloco[sub]" rows="2" class="ed-titulo-area" @input="mexeu"></textarea>
              <input v-else v-model="bloco[sub]" @input="mexeu">
              <small v-if="COM_QUEBRA.includes(sub)" class="sub">Enter muda de linha onde quiser.</small></div>
            <div class="erp-campo" v-if="LIGACAO_DO[sub]"><label>Ligação</label><input v-model="bloco[LIGACAO_DO[sub]]" @input="mexeu" placeholder="https://…"></div>
          </template>
          <template v-if="sub && aba==='estilo'">
            <div class="erp-campo"><label>{{ ehBotao(sub) && !ehLigacao(sub) ? 'Cor do botão' : 'Cor' }}</label>
              <cor-escolha :valor="est.cor" :atual="medido.cor" :paleta="paleta" @escolher="(c, n) => escolherCor('cor', c, n)"></cor-escolha></div>
            <div class="erp-campo" v-if="ehBotao(sub) && !ehLigacao(sub)"><label>Cor do texto</label>
              <cor-escolha :valor="est.cor_texto" :atual="medido.cor_texto" :paleta="paleta" @escolher="(c, n) => escolherCor('cor_texto', c, n)"></cor-escolha></div>
            <div class="erp-campo"><label>Letra</label>
              <select :value="val('fonte')" @change="porEst('fonte', $event.target.value)"><option v-for="f in fontesOpcoes" :key="f.v" :value="f.v">{{ f.l }}</option></select>
              <button v-if="est.fonte" class="ed-repor" @click="porEst('fonte', null)">↺ Repor</button></div>
            <div class="erp-campo" v-if="!ehBotao(sub)"><label>Tamanho</label>
              <num-passo :valor="val('tamanho')" min="8" max="96" passo="1" unidade="px" @mudar="(v) => porEst('tamanho', v)">
                <button v-if="est.tamanho" class="ed-repor" @click="porEst('tamanho', null)">↺ Repor</button></num-passo></div>
            <div class="erp-campo" v-if="ehBotao(sub)"><label>Tamanho</label>
              <div class="ed-seg"><button v-for="o in ['Pequeno','Médio','Grande']" :key="o" :class="{ativo: val('tamanho')===o}" @click="porEst('tamanho', o)">{{ o }}</button></div></div>
            <div class="erp-campo"><label>Peso</label>
              <div class="ed-seg"><button v-for="o in ['Normal','Negrito']" :key="o" :class="{ativo: val('peso')===o}" @click="porEst('peso', o)">{{ o }}</button></div></div>
            <div class="erp-campo"><label>Itálico</label>
              <div class="ed-seg"><button :class="{ativo: !val('italico')}" @click="porEst('italico', 0)">Não</button><button :class="{ativo: !!val('italico')}" @click="porEst('italico', 1)">Sim</button></div></div>
            <div class="erp-campo"><label>Espaçamento das letras</label>
              <num-passo :valor="val('espacamento')" min="-5" max="20" passo="0.5" unidade="px" @mudar="(v) => porEst('espacamento', v)">
                <button v-if="est.espacamento !== undefined" class="ed-repor" @click="porEst('espacamento', null)">↺ Repor</button></num-passo></div>
            <template v-if="ehBotao(sub) && !ehLigacao(sub)">
              <div class="erp-campo"><label>Cantos</label>
                <div class="ed-seg"><button v-for="o in ['Retos','Arredondados','Pílula']" :key="o" :class="{ativo: val('cantos')===o}" @click="porEst('cantos', o)">{{ o }}</button></div></div>
              <div class="erp-campo"><label>Largura</label>
                <div class="ed-seg"><button v-for="o in ['Automática','Toda a largura']" :key="o" :class="{ativo: val('largura')===o}" @click="porEst('largura', o)">{{ o }}</button></div></div>
            </template>
          </template>
          <p v-if="!sub && fixo(bloco) && aba==='conteudo'" class="sub ed-nota-fixo">{{ bloco.tipo === 'Rodapé' ? 'O logótipo, as redes, os contactos e a identificação legal vêm da Identidade de Marca no portal. O «Deixar de receber» está sempre lá.' : 'O logótipo e o site vêm da Identidade de Marca no portal.' }}<template v-if="bloco.tipo==='Cabeçalho' && bloco.variante !== 'Logótipo e ligações'"> Para pôr ligações no cabeçalho, escolha em «Estilo» o desenho «Logótipo e ligações».</template> Aspecto (desenho, logótipo, cores) em «Estilo».</p>
          <template v-if="!sub && fixo(bloco) && aba==='estilo'">
            <div class="erp-campo" v-if="!(bloco.tipo==='Rodapé' && bloco.variante==='Compacto')"><label>Tamanho do logótipo</label>
              <num-passo :valor="valFixo('logo','largura')" min="40" max="300" passo="5" unidade="px de largura" @mudar="(v) => porEstK('logo', 'largura', v)">
                <button v-if="estK('logo').largura" class="ed-repor" @click="porEstK('logo', 'largura', null)">↺ Repor</button></num-passo></div>
            <div class="erp-campo" v-if="bloco.tipo==='Cabeçalho' && bloco.variante !== 'Faixa da marca' && (medidoFixo.lig || estK('ligacoes').cor || bloco.variante === 'Logótipo e ligações')"><label>Cor das ligações</label>
              <cor-escolha :valor="estK('ligacoes').cor" :atual="medidoFixo.lig" :paleta="paleta" @escolher="(c, n) => { if (n && c) coresNovasJuntar(c); porEstK('ligacoes', 'cor', c); }"></cor-escolha></div>
            <div class="erp-campo" v-if="bloco.tipo==='Rodapé'"><label>Cor do texto</label>
              <cor-escolha :valor="estK('texto').cor" :atual="medidoFixo.txt" :paleta="paleta" @escolher="(c, n) => { if (n && c) coresNovasJuntar(c); porEstK('texto', 'cor', c); }"></cor-escolha></div>
          </template>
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
              <select :value="bloco[c.campo] || opcoes(c)[0]" @change="bloco[c.campo] = $event.target.value; mudou()"><option v-for="o in opcoes(c)" :key="o" :value="o">{{ o || (['espaco_cima','espaco_baixo'].includes(c.campo) ? 'Normal' : c.campo==='esconder_em' ? 'Nunca' : '—') }}</option></select>
            </div>
            <div class="erp-campo" v-else-if="c.tipo==='Color'">
              <label>{{ rotulo(c) }}</label>
              <cor-escolha :valor="bloco[c.campo]" :atual="''" :paleta="paleta" @escolher="(x, n) => { if (n && x) coresNovasJuntar(x); bloco[c.campo] = x || ''; mudou(); }"></cor-escolha>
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
            <div class="erp-campo" v-else-if="COM_QUEBRA.includes(c.campo)">
              <label>{{ rotulo(c) }}</label><textarea v-model="bloco[c.campo]" rows="2" class="ed-titulo-area" @input="mexeu"></textarea>
            </div>
            <div class="erp-campo" v-else>
              <label>{{ rotulo(c) }}</label><input v-model="bloco[c.campo]" @input="mexeu">
            </div>
            <small v-if="c.descricao" class="sub ed-desc">{{ c.descricao }}</small>
          </template>
          <p v-if="daLoja" class="sub ed-nota">Os produtos vêm da loja na hora: só os publicados e em stock ou sob encomenda, com as imagens e os preços da loja. O preço confirma-se ao aprovar e outra vez antes de sair.</p>
          <p v-if="['Vantagens em colunas','Números','Lista de artigos','Evento'].includes(bloco.tipo)" class="sub ed-nota">O conteúdo deste bloco vem dos campos da campanha («A mensagem»).</p>
        </template>
        <div v-else class="ed-dica"><b>Como se monta</b><p>Arraste uma secção ou um bloco da esquerda para a tela, ou clique nele para o pôr a seguir ao escolhido.</p><p>Clique num bloco da tela para o editar aqui. ⠿ arrasta, ⧉ duplica, ✕ apaga.</p><p><b>Duplo clique num texto</b> para escrever no próprio email; nos textos há negrito, itálico e ligação. <code v-pre>{{nome|Cliente}}</code> põe o nome da pessoa (ou «Cliente» se não houver).</p><p>O cabeçalho e o rodapé legal são da marca e estão sempre lá: clique neles para mudar o desenho, o tamanho do logótipo e as cores.</p><p>Como no Elementor, cada bloco tem três separadores: <b>Conteúdo</b> (textos, imagens, ligações), <b>Estilo</b> (desenho, fundo, cores) e <b>Avançado</b> (espaços, esconder, quem vê).</p><p><b>Clique num título, texto ou botão</b> da tela para o editar à parte: o texto e, em «Estilo», a letra, a cor (as da marca ou outra), o tamanho, o peso, o itálico, o espaçamento das letras e — nos botões — os cantos e a largura.</p><p><b>✉ Ver na caixa de correio</b> mostra o email como chega, no computador e no telemóvel.</p><p>No fim, «Guardar» (em cima, à direita) grava e volta à campanha.</p></div>
      </aside>
      </div>
    </div>`,
  };
}
