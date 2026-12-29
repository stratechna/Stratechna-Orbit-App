// Abre as páginas principais do Orbit num Chromium sem ecrã e falha se alguma rebentar (02-12-2026).
// Chamado por ferramentas/ensaio-imagem.sh. Uso: node ferramentas/ensaio-navegador.mjs <endereço>
// Precisa de `playwright` (o fluxo instala-o). A palavra-passe do utilizador de ensaio vem em ORBIT_ENSAIO_ADMIN.
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = process.argv[2] || "http://localhost:8000";
const PW = process.env.ORBIT_ENSAIO_ADMIN;
if (!PW) { console.error("falta ORBIT_ENSAIO_ADMIN"); process.exit(2); }
fs.mkdirSync("ensaio", { recursive: true });

// Cada página: o caminho, o que TEM de aparecer (a nossa peça) e quanto tempo se espera.
// O Início é o caso de 02-12: o orbit.js substitui a grelha do Frappe por #orbit-pagina.
const PAGINAS = [
  // Só aviso: num site acabado de criar, o desk do Frappe 16.62 fica num ciclo /desk ↔ /apps (não acontece nos
  // tenants). O que partiu a 02-12 apanha-se com a verificação das funções do Frappe, mais abaixo, que bloqueia.
  { nome: "inicio", url: "/desk", espera: "#orbit-pagina", tempo: 30000, soAviso: true },
  { nome: "orbit", url: "/orbit", espera: "#app > :not(.arranque)", tempo: 45000 },
  { nome: "orbit-crm", url: "/orbit?app=crm", espera: "#app > :not(.arranque)", tempo: 45000 },
  { nome: "erp-orcamento", url: "/app/quotation/new?classico=1", espera: ".form-layout", tempo: 45000 },
  // 29-12-2026: o ecrã original só com ?classico=1; sem ele, os endereços antigos abrem no /orbit (orbit/enderecos.py)
  { nome: "crm", url: "/crm?classico=1", espera: "#app *", tempo: 45000 },
  { nome: "helpdesk", url: "/helpdesk?classico=1", espera: "#app *", tempo: 45000 },
  { nome: "helpdesk-novo", url: "/helpdesk/tickets", espera: ".nav .marca", tempo: 45000 },
];

// O nosso JavaScript que corre dentro do desk do Frappe, e as funções que ele só usa se existirem (guardadas).
const FICHEIROS_JS = ["orbit/public/js/orbit.js", "orbit/public/js/orbit-corrector.js", "orbit/public/js/orbit-chamadas.js"];
const OPCIONAIS = new Set(["utils.get_route_for_icon", "utils.sidebar_for_module", "ui.sidebar_item.get_route",
  "app.sidebar.module_landing_route"]);

const navegador = await chromium.launch();
const contexto = await navegador.newContext({ viewport: { width: 1400, height: 900 }, locale: "pt-PT" });
const r = await contexto.request.post(`${BASE}/api/method/login`, { form: { usr: "ensaio@exemplo.pt", pwd: PW } });
if (!r.ok()) { console.error("ERRO: não consegui entrar no site de ensaio:", r.status()); process.exit(1); }

let falhas = 0;
for (const p of PAGINAS) {
  const pagina = await contexto.newPage();
  const erros = [];
  const notas = [];   // só para o diagnóstico: consola e respostas do servidor com erro
  pagina.on("pageerror", (e) => erros.push(String(e && e.stack || e).split("\n").slice(0, 3).join(" | ")));
  pagina.on("console", (m) => { if (m.type() === "error") notas.push("consola: " + m.text().slice(0, 300)); });
  pagina.on("response", (r) => { if (r.status() >= 400 && !r.url().includes("/socket.io/")) notas.push(`HTTP ${r.status()} ${r.url().replace(BASE, "")}`); });
  let aviso = "";
  try {
    await pagina.goto(BASE + p.url, { waitUntil: "domcontentloaded", timeout: p.tempo });
    await pagina.waitForSelector(p.espera, { timeout: p.tempo, state: "attached" });
    await pagina.waitForTimeout(3000); // deixa correr os relógios de arranque (o Início monta-se em intervalos)
  } catch (e) {
    aviso = `não apareceu «${p.espera}»`;
  }
  await pagina.screenshot({ path: `ensaio/${p.nome}.png`, fullPage: false }).catch(() => {});
  if (aviso) {
    fs.writeFileSync(`ensaio/${p.nome}.html`, await pagina.content().catch(() => ""));
    const estado = await pagina.evaluate(() => ({
      rota: window.frappe && frappe.get_route && frappe.get_route(),
      icones: (window.frappe && frappe.boot && (frappe.boot.desktop_icons || []).length),
      setup: window.frappe && frappe.boot && frappe.boot.setup_complete,
      contentor: document.querySelectorAll(".desktop-container").length,
      paginas: [...document.querySelectorAll(".page-container")].map((x) => x.id + (x.offsetParent ? "*" : "")).join(","),
      orbit: !!(window.frappe && frappe.boot && frappe.boot.orbit_apps),
    })).catch((e) => ({ erro: String(e) }));
    notas.unshift("estado: " + JSON.stringify(estado));
  }
  const unicos = [...new Set(erros)];
  if (p.nome === "erp-orcamento" && !aviso) {
    // As funções do Frappe que o nosso JS chama têm de existir no desk desta imagem (02-12: o 16.62 tirou
    // frappe.utils.get_route_for_icon e o Início rebentou). A lista sai dos próprios ficheiros.
    const usadas = new Set();
    for (const f of FICHEIROS_JS) {
      for (const m of fs.readFileSync(f, "utf8").matchAll(/\bfrappe\.([A-Za-z_]+(?:\.[A-Za-z_]+)*)\(/g)) usadas.add(m[1].replace(/\.bind$/, ""));
    }
    const faltam = await pagina.evaluate((nomes) => nomes.filter((n) => {
      let o = window.frappe;
      for (const k of n.split(".")) { if (o == null) return true; o = o[k]; }
      return typeof o !== "function";
    }), [...usadas]);
    const graves = faltam.filter((n) => !OPCIONAIS.has(n));
    console.log(`  funções do Frappe usadas pelo nosso JS: ${usadas.size}; em falta: ${faltam.join(", ") || "nenhuma"}`);
    if (graves.length) erros.push("funções do Frappe que deixaram de existir: " + graves.join(", "));
  }
  const unicos2 = [...new Set(erros)];
  if (p.soAviso && (aviso || unicos2.length)) {
    console.log(`⚠ ${p.nome} (${p.url})${aviso ? " — " + aviso : ""} (só aviso)`);
    unicos2.slice(0, 5).forEach((x) => console.log("    excepção: " + x));
  } else if (aviso || unicos2.length) {
    falhas++;
    console.log(`✗ ${p.nome} (${p.url})${aviso ? " — " + aviso : ""}`);
    unicos2.slice(0, 5).forEach((x) => console.log("    excepção: " + x));
    console.log("    endereço final: " + pagina.url().replace(BASE, ""));
    [...new Set(notas)].slice(0, 12).forEach((x) => console.log("    " + x));
  } else {
    console.log(`✓ ${p.nome} (${p.url})`);
  }
  await pagina.close();
}
await navegador.close();
if (falhas) { console.error(`ERRO: ${falhas} página(s) do ensaio falharam — ver capturas em ensaio/`); process.exit(1); }
console.log("ensaio no navegador: tudo certo");
