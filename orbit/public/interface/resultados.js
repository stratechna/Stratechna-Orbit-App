// Resultados de uma campanha (E3, 03-12-2026; docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md): resumo com as taxas
// sobre os entregues (D1), automáticas à parte (D2), primeiras 48 h, mapa de cliques sobre a mensagem, dispositivos
// e programas, quem fez o quê (com exportação) e «Reenviar a quem não abriu» (D9). Fala com orbit.marketing.estatisticas.
import { ref, computed, onMounted, watch } from "./vendor/vue.esm-browser.prod.js";

const M = "orbit.marketing.estatisticas.";
const FILTROS = [["todos", "Todos"], ["abriu", "Abriram"], ["clicou", "Clicaram"], ["nao_abriu", "Não abriram"],
  ["saiu", "Saíram"], ["devolveu", "Devolvidos e queixas"]];
const pct = (v) => (v === null || v === undefined ? "—" : String(v).replace(".", ",") + " %");
const euros = (v) => (Number(v) || 0).toLocaleString("pt-PT", { style: "currency", currency: "EUR" });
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
        ].concat(r.value.receita && r.value.receita.ligada ? [["Receita (sem IVA)", euros(r.value.receita.valor), r.value.receita.encomendas + " encomenda(s) nas lojas"]] : []);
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
      return { r, erro, aba, filtro, lista, a, escolher, verPessoas, maxH, cartoes, exportar, reenviar, pct, data, euros, FILTROS, link, carregar };
    },
    template: `<section class="cartao erp-sec mkt-res"><header><b>Resultados</b>
      <span class="sub" v-if="r && r.resumo.primeiro">Saiu a {{ data(r.resumo.primeiro) }}<template v-if="r.resumo.base_estimada"> · taxas sobre os enviados menos os devolvidos (sem avisos de entrega)</template><template v-else> · taxas sobre os entregues</template></span>
      <span style="margin-left:auto;display:flex;gap:6px"><button class="btn sm" @click="carregar">Atualizar</button>
        <button v-if="r && ['Enviada','A enviar','Pausada'].includes(r.estado)" class="btn sm prim" :disabled="a" @click="reenviar">Reenviar a quem não abriu</button></span></header>
      <div v-if="erro" class="aviso" style="margin:0 16px 14px">{{ erro }}</div>
      <div v-else-if="!r" class="carregar">A contar…</div>
      <div v-else style="padding:0 16px 14px">
        <div class="mkt-res-cartoes"><div v-for="c in cartoes" :key="c[0]" class="mkt-res-cartao"><small>{{ c[0] }}</small><b>{{ c[1] }}</b><span class="sub">{{ c[2] }}</span></div></div>
        <div v-if="r.ab" class="mkt-res-ab" style="margin-top:12px;border:1px solid var(--borda, #e3e3e0);border-radius:8px;padding:10px 12px">
          <div style="display:flex;gap:8px;align-items:baseline;flex-wrap:wrap"><b style="font-size:13px">Teste A/B do assunto</b>
            <span class="etq">{{ r.ab.estado }}</span>
            <span v-if="r.ab.estado==='A testar'" class="sub">{{ r.ab.decidir_em ? 'escolhe o vencedor a ' + data(r.ab.decidir_em) : 'a enviar a parte do teste' }} · ganha quem tiver mais {{ r.ab.criterio.toLowerCase() }}</span></div>
          <div v-if="r.ab.estado!=='Sem teste (lista pequena)'" class="tabela-wrap" style="margin:8px 0 0"><table><thead><tr><th></th><th>Assunto</th><th>Entregues</th><th>Abertura</th><th>Clique</th></tr></thead><tbody>
            <tr v-for="v in ['A','B']" :key="v" style="cursor:default"><td><b>{{ v }}</b><span v-if="r.ab.vencedor===v" class="etq" style="margin-left:6px">vencedor</span></td>
              <td style="max-width:360px">{{ r.ab.assuntos[v] }}</td><td>{{ (r.ab.contas[v] || {}).base || 0 }}</td>
              <td>{{ pct((r.ab.contas[v] || {}).abertura) }}</td><td>{{ pct((r.ab.contas[v] || {}).clique) }}</td></tr></tbody></table></div>
          <div v-if="r.ab.resultado" class="sub" style="font-size:12px;margin-top:6px">{{ r.ab.resultado }}</div></div>
        <div class="vistas" style="padding:12px 0 8px"><button v-for="x in [['resumo','Primeiras 48 h'],['mapa','Mapa de cliques'],['ligacoes','Ligações'],['aparelhos','Dispositivos e programas'],['pessoas','Quem fez o quê']].concat(r.receita && r.receita.ligada ? [['encomendas','Encomendas']] : [])" :key="x[0]" :class="{ativo: aba===x[0]}" @click="escolher(x[0])">{{ x[1] }}</button></div>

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

        <div v-else-if="aba==='encomendas'">
          <p class="sub" style="margin:0 0 8px;font-size:13px">Encomendas das lojas atribuídas a esta campanha: vindas de uma ligação do email, ou de quem clicou nele nos 7 dias antes de comprar. Valor sem IVA, sem o que foi reembolsado.</p>
          <div v-if="!r.receita.lista.length" class="sub">Ainda nenhuma encomenda.</div>
          <div v-else class="tabela-wrap" style="margin:0"><table><thead><tr><th>Encomenda</th><th>Cliente</th><th>Data</th><th>Estado</th><th>Valor</th><th>Atribuída por</th></tr></thead><tbody>
            <tr v-for="e in r.receita.lista" :key="e.name" style="cursor:default"><td><b>#{{ e.numero }}</b><div class="sub">{{ e.canal }}</div></td><td>{{ e.cliente_nome }}<div class="sub">{{ e.cliente_email }}</div></td>
              <td class="sub">{{ data(e.criada) }}</td><td><span class="etq">{{ e.estado_nome }}</span></td><td><b>{{ euros(e.valor) }}</b></td><td class="sub">{{ e.atribuicao }}</td></tr></tbody></table></div>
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

// Painel do Marketing (E4, 03-12-2026): os últimos 7/30/90/365 dias contra o período anterior, a tendência dos
// últimos 12 meses, as campanhas e as automações (ordenáveis) e as listas, com separadores por marca.
const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
export function criarMktPainel({ api, link }) {
  return {
    setup() {
      const p = ref(null), dias = ref(30), marca = ref(""), ordem = ref(["enviada_em", -1]), erro = ref("");
      const carregar = async () => {
        p.value = null; erro.value = "";
        try { p.value = await api(M + "painel", { dias: dias.value, marca: marca.value || undefined }); }
        catch (e) { erro.value = "Não foi possível ler o painel."; }
      };
      const dif = (k) => {
        if (!p.value) return null;
        const a = p.value.actual.taxas[k], b = p.value.anterior.taxas[k];
        if (a === null || a === undefined || b === null || b === undefined) return null;
        return Math.round((a - b) * 10) / 10;
      };
      const cartoes = computed(() => {
        if (!p.value) return [];
        const s = p.value.actual, t = s.taxas;
        return [["Campanhas enviadas", s.campanhas, null, ""], ["Emails enviados", s.enviados, null, s.entregues ? s.entregues + " entregues" : ""],
          ["Abertura", pct(t.abertura), dif("abertura"), s.abriram + " pessoas"], ["Clique", pct(t.clique), dif("clique"), s.clicaram + " pessoas"],
          ["Cliques / aberturas", pct(t.ctor), dif("ctor"), "CTOR"], ["Saídas", pct(t.saida), dif("saida"), s.sairam + " pessoas"],
          ["Devolvidos", pct(t.devolucao), dif("devolucao"), s.devolvidos + " · queixas " + s.queixas], ["Abertas por programas", s.automaticas, null, "fora das taxas"]]
          .concat(s.lojas_ligadas && s.receita ? [["Receita (sem IVA)", euros(s.receita.valor), null, s.receita.encomendas + " encomenda(s) · antes " + euros((p.value.anterior.receita || {}).valor)]] : []);
      });
      const valor = (x, k) => (k.startsWith("t:") ? (x.taxas[k.slice(2)] ?? -1) : k === "receita" ? ((x.receita || {}).valor || 0) : x[k] ?? "");
      const campanhas = computed(() => {
        if (!p.value) return [];
        const [k, s] = ordem.value;
        return [...p.value.campanhas].sort((a, b) => (valor(a, k) > valor(b, k) ? s : valor(a, k) < valor(b, k) ? -s : 0));
      });
      const ordenar = (k) => { ordem.value = [k, ordem.value[0] === k ? -ordem.value[1] : -1]; };
      const seta = (k) => (ordem.value[0] === k ? (ordem.value[1] < 0 ? " ▾" : " ▴") : "");
      const maxMes = computed(() => Math.max(1, ...((p.value && p.value.meses) || []).map((m) => m.enviados)));
      const nomeMes = (m) => { const [a, n] = m.split("-"); return MESES[+n - 1] + " " + a.slice(2); };
      watch([dias, marca], carregar);
      onMounted(carregar);
      const abrir = (dt, n) => { location.hash = link(dt, n); };
      return { p, dias, marca, erro, cartoes, campanhas, ordenar, seta, maxMes, nomeMes, pct, data, euros, abrir, carregar };
    },
    template: `<div><div class="pad" style="padding-bottom:12px"><h1>Painel do Marketing</h1><div class="sub">Taxas sobre os emails entregues, sem as aberturas feitas por programas. A seta compara com o período anterior.</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center">
        <div class="vistas" style="padding:0"><button v-for="d in [7,30,90,365]" :key="d" :class="{ativo: dias===d}" @click="dias=d">{{ d===365 ? '12 meses' : d + ' dias' }}</button></div>
        <div v-if="p && p.marcas.length > 1" class="vistas" style="padding:0"><button :class="{ativo: !marca}" @click="marca=''">Todas as marcas</button><button v-for="m in p.marcas" :key="m" :class="{ativo: marca===m}" @click="marca=m">{{ m }}</button></div></div></div>
      <div v-if="erro" class="aviso" style="margin:0 16px">{{ erro }}</div>
      <div v-else-if="!p" class="carregar">A contar…</div>
      <div v-else class="pad" style="padding-top:0;display:flex;flex-direction:column;gap:14px">
        <div class="mkt-res-cartoes"><div v-for="c in cartoes" :key="c[0]" class="mkt-res-cartao"><small>{{ c[0] }}</small>
          <b>{{ c[1] }}<span v-if="c[2] !== null" class="mkt-res-dif" :class="{sobe: (c[0]==='Saídas'||c[0]==='Devolvidos') ? c[2] < 0 : c[2] > 0, desce: (c[0]==='Saídas'||c[0]==='Devolvidos') ? c[2] > 0 : c[2] < 0}">{{ c[2] > 0 ? '▲' : c[2] < 0 ? '▼' : '=' }} {{ Math.abs(c[2]).toString().replace('.', ',') }}</span></b><span class="sub">{{ c[3] }}</span></div></div>

        <section class="cartao erp-sec"><header><b>Últimos 12 meses</b><span class="sub">barras: emails enviados · linhas: abertura e clique</span></header>
          <div v-if="!p.meses.length" class="sub" style="padding:0 16px 14px">Ainda não saiu nenhum email.</div>
          <div v-else style="padding:0 16px 14px"><div class="mkt-pn-meses">
            <div v-for="m in p.meses" :key="m.mes" class="mkt-pn-mes" :title="m.enviados + ' enviados · abertura ' + pct(m.taxas.abertura) + ' · clique ' + pct(m.taxas.clique) + (m.receita && m.receita.encomendas ? ' · receita ' + euros(m.receita.valor) : '')">
              <span class="sub" style="font-size:11px">{{ pct(m.taxas.abertura) }}</span><i :style="{height: (4 + 96*m.enviados/maxMes) + 'px'}"></i><small>{{ nomeMes(m.mes) }}</small></div></div>
            <div v-if="p.actual.receita_meses && p.actual.receita_meses.length" class="sub" style="font-size:12px;margin-top:8px">Receita atribuída por mês (sem IVA): <span v-for="x in p.actual.receita_meses" :key="x.mes" style="margin-right:10px">{{ nomeMes(x.mes) }} {{ euros(x.valor) }}</span></div></div></section>

        <section class="cartao erp-sec"><header><b>Campanhas</b><span class="sub">{{ p.campanhas.length }} com envios{{ marca ? ' da marca ' + marca : '' }}</span></header>
          <div v-if="!p.campanhas.length" class="sub" style="padding:0 16px 14px">Nenhuma campanha enviada.</div>
          <div v-else class="tabela-wrap" style="margin:0 16px 14px"><table><thead><tr>
            <th @click="ordenar('titulo')" style="cursor:pointer">Campanha{{ seta('titulo') }}</th><th @click="ordenar('enviada_em')" style="cursor:pointer">Saiu{{ seta('enviada_em') }}</th>
            <th @click="ordenar('enviados')" style="cursor:pointer">Enviados{{ seta('enviados') }}</th><th @click="ordenar('t:abertura')" style="cursor:pointer">Abertura{{ seta('t:abertura') }}</th>
            <th @click="ordenar('t:clique')" style="cursor:pointer">Clique{{ seta('t:clique') }}</th><th @click="ordenar('t:ctor')" style="cursor:pointer">CTOR{{ seta('t:ctor') }}</th>
            <th @click="ordenar('t:saida')" style="cursor:pointer">Saídas{{ seta('t:saida') }}</th><th @click="ordenar('t:devolucao')" style="cursor:pointer">Devolvidos{{ seta('t:devolucao') }}</th><th v-if="p.actual.lojas_ligadas" @click="ordenar('receita')" style="cursor:pointer">Receita{{ seta('receita') }}</th></tr></thead><tbody>
            <tr v-for="c in campanhas" :key="c.name" @click="abrir('Campanha de Marketing', c.name)"><td><b>{{ c.titulo || c.name }}</b><div class="sub">{{ c.name }}<template v-if="c.marca"> · {{ c.marca }}</template></div></td>
              <td class="sub">{{ data(c.enviada_em) }}</td><td>{{ c.enviados }}</td><td>{{ pct(c.taxas.abertura) }}</td><td>{{ pct(c.taxas.clique) }}</td><td>{{ pct(c.taxas.ctor) }}</td><td>{{ pct(c.taxas.saida) }}</td><td>{{ pct(c.taxas.devolucao) }}</td><td v-if="p.actual.lojas_ligadas">{{ c.receita && c.receita.encomendas ? euros(c.receita.valor) : '—' }}</td></tr></tbody></table></div></section>

        <section v-if="p.automacoes.length" class="cartao erp-sec"><header><b>Automações</b><span class="sub">envios no período</span></header>
          <div class="tabela-wrap" style="margin:0 16px 14px"><table><thead><tr><th>Automação</th><th>Enviados</th><th>Abertura</th><th>Clique</th><th>Saídas</th><th v-if="p.actual.lojas_ligadas">Receita</th></tr></thead><tbody>
            <tr v-for="a in p.automacoes" :key="a.name" @click="abrir('Automacao de Marketing', a.name)"><td><b>{{ a.titulo }}</b><div class="sub">{{ a.name }}<template v-if="a.marca"> · {{ a.marca }}</template></div></td><td>{{ a.enviados }}</td><td>{{ pct(a.taxas.abertura) }}</td><td>{{ pct(a.taxas.clique) }}</td><td>{{ pct(a.taxas.saida) }}</td><td v-if="p.actual.lojas_ligadas">{{ a.receita && a.receita.encomendas ? euros(a.receita.valor) : '—' }}</td></tr></tbody></table></div></section>

        <section class="cartao erp-sec"><header><b>Listas</b><span class="sub">tamanho hoje e envolvimento nas campanhas dos últimos 90 dias que as usaram</span></header>
          <div class="tabela-wrap" style="margin:0 16px 14px"><table><thead><tr><th>Lista</th><th>Podem receber</th><th>Campanhas</th><th>Enviados</th><th>Abertura</th><th>Clique</th><th>Saídas</th></tr></thead><tbody>
            <tr v-for="l in p.listas" :key="l.name" style="cursor:default"><td>{{ l.name }}<span v-if="!l.lista" class="sub"> · segmento</span></td><td>{{ l.contactaveis }}</td><td>{{ l.campanhas || '—' }}</td><td>{{ l.enviados || '—' }}</td>
              <td>{{ pct(l.taxas.abertura) }}</td><td>{{ pct(l.taxas.clique) }}</td><td>{{ pct(l.taxas.saida) }}</td></tr></tbody></table></div>
          <div v-if="p.saidas.length" class="sub" style="padding:0 16px 14px;font-size:12px">Saídas por mês: <span v-for="s in p.saidas" :key="s.mes" style="margin-right:10px">{{ nomeMes(s.mes) }} {{ s.saidas }}</span></div></section>
      </div></div>`,
  };
}
