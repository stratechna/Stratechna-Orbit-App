// Resultados de uma campanha (E3, 03-12-2026; docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md): resumo com as taxas
// sobre os entregues (D1), automáticas à parte (D2), primeiras 48 h, mapa de cliques sobre a mensagem, dispositivos
// e programas, quem fez o quê (com exportação) e «Reenviar a quem não abriu» (D9). Fala com orbit.marketing.estatisticas.
import { ref, computed, onMounted } from "./vendor/vue.esm-browser.prod.js";

const M = "orbit.marketing.estatisticas.";
const FILTROS = [["todos", "Todos"], ["abriu", "Abriram"], ["clicou", "Clicaram"], ["nao_abriu", "Não abriram"],
  ["saiu", "Saíram"], ["devolveu", "Devolvidos e queixas"]];
const pct = (v) => (v === null || v === undefined ? "—" : String(v).replace(".", ",") + " %");
const data = (v) => (v ? new Date(String(v).replace(" ", "T")).toLocaleString("pt-PT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");

export function criarMktResultados({ api, toast, link }) {
  return {
    props: ["doc"],
    setup(props) {
      const r = ref(null), erro = ref(""), aba = ref("resumo"), filtro = ref("todos"), lista = ref(null), a = ref(false);
      const carregar = async () => {
        try { r.value = await api(M + "resultados", { campanha: props.doc.name }); }
        catch (e) { erro.value = "Não foi possível ler os resultados."; }
      };
      const verPessoas = async (f) => {
        filtro.value = f || filtro.value; lista.value = null;
        lista.value = await api(M + "pessoas", { campanha: props.doc.name, filtro: filtro.value, quantos: 500 });
      };
      const escolher = (x) => { aba.value = x; if (x === "pessoas" && !lista.value) verPessoas(); };
      const maxH = computed(() => Math.max(1, ...((r.value && r.value.horas) || []).map((h) => h.aberturas + h.cliques)));
      const cartoes = computed(() => {
        if (!r.value) return [];
        const s = r.value.resumo, t = s.taxas;
        return [
          ["Enviados", s.enviados + (s.simulados ? " (+" + s.simulados + " simulados)" : ""), s.na_fila ? s.na_fila + " na fila" : ""],
          ["Entregues", s.base_estimada ? "—" : s.entregues, s.base_estimada ? "sem avisos de entrega" : pct(t.entrega)],
          ["Abertura", pct(t.abertura), s.abriram + " pessoas · " + s.aberturas + " aberturas"],
          ["Clique", pct(t.clique), s.clicaram + " pessoas · " + s.cliques + " cliques"],
          ["Cliques / aberturas", pct(t.ctor), "CTOR"],
          ["Saíram", pct(t.saida), s.sairam + " pessoas"],
          ["Devolvidos", pct(t.devolucao), s.devolvidos + " · queixas " + s.queixas],
          ["Abertas por programas", s.automaticas, "fora das taxas"],
        ];
      });
      const exportar = async () => {
        const d = await api(M + "pessoas", { campanha: props.doc.name, filtro: filtro.value, quantos: 5000 });
        const cols = ["email", "nome_destinatario", "estado", "enviado_em", "entregue_em", "aberto_em", "aberturas", "clicado_em", "cliques", "saiu_em"];
        const esc = (v) => '"' + String(v ?? "").replace(/"/g, '""') + '"';
        const csv = [cols.join(";")].concat(d.linhas.map((l) => cols.map((c) => esc(l[c])).join(";"))).join("\n");
        const b = new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" });
        const u = URL.createObjectURL(b); const el = document.createElement("a");
        el.href = u; el.download = props.doc.name + "-" + filtro.value + ".csv"; el.click(); URL.revokeObjectURL(u);
      };
      const reenviar = async () => {
        if (!confirm("Criar uma campanha nova, em rascunho, só para quem recebeu esta e não a abriu?")) return;
        a.value = true;
        try {
          const x = await api(M + "reenviar_a_quem_nao_abriu", { campanha: props.doc.name }, true);
          toast("Campanha " + x.name + " criada em rascunho (" + x.destinatarios + " pessoas). Reveja o assunto.");
          location.hash = link("Campanha de Marketing", x.name);
        } finally { a.value = false; }
      };
      onMounted(carregar);
      return { r, erro, aba, filtro, lista, a, escolher, verPessoas, maxH, cartoes, exportar, reenviar, pct, data, FILTROS, link, carregar };
    },
    template: `<section class="cartao erp-sec mkt-res"><header><b>Resultados</b>
      <span class="sub" v-if="r && r.resumo.primeiro">Saiu a {{ data(r.resumo.primeiro) }}<template v-if="r.resumo.base_estimada"> · taxas sobre os enviados menos os devolvidos (sem avisos de entrega)</template><template v-else> · taxas sobre os entregues</template></span>
      <span style="margin-left:auto;display:flex;gap:6px"><button class="btn sm" @click="carregar">Atualizar</button>
        <button v-if="r && ['Enviada','A enviar','Pausada'].includes(r.estado)" class="btn sm prim" :disabled="a" @click="reenviar">Reenviar a quem não abriu</button></span></header>
      <div v-if="erro" class="aviso" style="margin:0 16px 14px">{{ erro }}</div>
      <div v-else-if="!r" class="carregar">A contar…</div>
      <div v-else style="padding:0 16px 14px">
        <div class="mkt-res-cartoes"><div v-for="c in cartoes" :key="c[0]" class="mkt-res-cartao"><small>{{ c[0] }}</small><b>{{ c[1] }}</b><span class="sub">{{ c[2] }}</span></div></div>
        <div class="vistas" style="padding:12px 0 8px"><button v-for="x in [['resumo','Primeiras 48 h'],['mapa','Mapa de cliques'],['ligacoes','Ligações'],['aparelhos','Dispositivos e programas'],['pessoas','Quem fez o quê']]" :key="x[0]" :class="{ativo: aba===x[0]}" @click="escolher(x[0])">{{ x[1] }}</button></div>

        <div v-if="aba==='resumo'">
          <div v-if="!r.horas.length" class="sub">Ainda não saiu.</div>
          <template v-else><svg class="mkt-res-horas" viewBox="0 0 480 120" preserveAspectRatio="none" role="img" aria-label="Aberturas e cliques por hora">
            <g v-for="(h,i) in r.horas" :key="i"><rect :x="i*10+1" :width="8" :y="110 - 100*(h.aberturas+h.cliques)/maxH" :height="100*h.aberturas/maxH" fill="#8a9bb0"><title>{{ i }}.ª hora: {{ h.aberturas }} aberturas, {{ h.cliques }} cliques</title></rect>
              <rect :x="i*10+1" :width="8" :y="110 - 100*h.cliques/maxH" :height="100*h.cliques/maxH" fill="#b20009"/></g>
            <line x1="0" y1="110" x2="480" y2="110" stroke="#ccd" stroke-width="1"/></svg>
            <div class="sub" style="display:flex;justify-content:space-between;font-size:12px"><span>1.ª hora</span><span><i class="mkt-res-ponto" style="background:#8a9bb0"></i>aberturas <i class="mkt-res-ponto" style="background:#b20009"></i>cliques (sem os automáticos)</span><span>48.ª hora</span></div></template>
        </div>

        <div v-else-if="aba==='mapa'">
          <p class="sub" style="margin:0 0 8px;font-size:13px">Ao lado de cada ligação: a parte das pessoas que clicou nela, e quantas foram.</p>
          <iframe v-if="r.mapa" sandbox="" :srcdoc="r.mapa" style="width:100%;height:72vh;border:0;background:#f2f2f0;border-radius:8px"></iframe>
          <div v-else class="sub">Não foi possível desenhar a mensagem.</div>
        </div>

        <div v-else-if="aba==='ligacoes'">
          <div v-if="!r.ligacoes.length" class="sub">Ainda ninguém clicou.</div>
          <div v-else class="tabela-wrap" style="margin:0"><table><thead><tr><th>Ligação</th><th>Pessoas</th><th>Cliques</th><th>Parte</th></tr></thead><tbody>
            <tr v-for="l in r.ligacoes" :key="l.i" style="cursor:default"><td style="max-width:420px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><a :href="l.url" target="_blank" rel="noopener">{{ l.url }}</a></td><td>{{ l.pessoas }}</td><td>{{ l.cliques }}</td>
              <td style="min-width:140px"><span class="mkt-res-barra"><i :style="{width: (l.parte||0) + '%'}"></i></span> {{ pct(l.parte) }}</td></tr></tbody></table></div>
        </div>

        <div v-else-if="aba==='aparelhos'" class="mkt-res-duas">
          <div v-for="g in [['Dispositivos', r.dispositivos], ['Programas de correio', r.programas]]" :key="g[0]"><b style="font-size:13px">{{ g[0] }}</b>
            <div v-if="!g[1].length" class="sub">Sem dados ainda.</div>
            <div v-for="x in g[1]" :key="x.nome" class="mkt-res-linha"><span>{{ x.nome }}</span><span class="mkt-res-barra"><i :style="{width: (x.parte||0) + '%'}"></i></span><span class="sub">{{ pct(x.parte) }} · {{ x.pessoas }}</span></div></div>
        </div>

        <div v-else-if="aba==='pessoas'">
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px">
            <button v-for="f in FILTROS" :key="f[0]" class="reg-chip" :class="{ativo: filtro===f[0]}" @click="verPessoas(f[0])">{{ f[1] }}</button>
            <button class="btn sm" style="margin-left:auto" @click="exportar">Exportar CSV</button></div>
          <div v-if="!lista" class="carregar">A ler…</div>
          <template v-else><div class="sub" style="margin-bottom:6px">{{ lista.total }} pessoa(s)<template v-if="lista.total > lista.linhas.length"> — a mostrar {{ lista.linhas.length }}; o CSV leva todas</template></div>
            <div class="tabela-wrap" style="margin:0;max-height:460px"><table><thead><tr><th>Email</th><th>Estado</th><th>Entregue</th><th>Abriu</th><th>Clicou</th><th>Saiu</th></tr></thead><tbody>
              <tr v-for="l in lista.linhas" :key="l.name" style="cursor:default"><td><a v-if="l.referencia_doctype && l.referencia_nome" :href="link(l.referencia_doctype, l.referencia_nome)">{{ l.email }}</a><template v-else>{{ l.email }}</template><div v-if="l.nome_destinatario" class="sub">{{ l.nome_destinatario }}</div></td>
                <td><span class="etq" :title="l.erro || ''">{{ l.estado }}</span></td><td class="sub">{{ data(l.entregue_em) }}</td>
                <td>{{ data(l.aberto_em) }}<span v-if="l.aberturas > 1" class="sub"> ×{{ l.aberturas }}</span></td>
                <td>{{ data(l.clicado_em) }}<span v-if="l.cliques > 1" class="sub"> ×{{ l.cliques }}</span></td><td class="sub">{{ data(l.saiu_em) }}</td></tr></tbody></table></div></template>
        </div>
      </div></section>`,
  };
}
