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
  { nome: "inicio", url: "/desk", espera: "#orbit-pagina", tempo: 45000 },
  { nome: "orbit", url: "/orbit", espera: "#app > :not(.arranque)", tempo: 45000 },
  { nome: "orbit-crm", url: "/orbit?app=crm", espera: "#app > :not(.arranque)", tempo: 45000 },
  { nome: "erp-orcamento", url: "/app/quotation/new", espera: ".form-layout", tempo: 45000 },
  { nome: "crm", url: "/crm", espera: "#app *", tempo: 45000 },
  { nome: "helpdesk", url: "/helpdesk", espera: "#app *", tempo: 45000 },
];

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
  if (aviso || unicos.length) {
    falhas++;
    console.log(`✗ ${p.nome} (${p.url})${aviso ? " — " + aviso : ""}`);
    unicos.slice(0, 5).forEach((x) => console.log("    excepção: " + x));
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
