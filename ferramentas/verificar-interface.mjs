// Verificação da interface /orbit antes de construir a imagem (20-11-2026).
// Avalia o app.js com um Vue de mentira: apanha erros de sintaxe e, sobretudo, referências a componentes antes de
// estarem definidos (ReferenceError na carga) — que a verificação de sintaxe deixa passar e deixam o /orbit em branco.
import fs from "fs";
import os from "os";
import path from "path";
const fonte = process.argv[2] || "orbit/public/interface/app.js";
const pasta = path.dirname(fonte);
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "orbit-interface-"));
const VUE = "const createApp=()=>{const a={mount(){},component(){return a},config:{globalProperties:{}}};return a},reactive=(x)=>x,ref=(x)=>({value:x}),computed=()=>({}),watch=()=>{},onMounted=()=>{},onUnmounted=()=>{},nextTick=()=>{};";
// 03-12-2026: o app.js também importa módulos da mesma pasta (ex.: editor-email.js?v=131). Cada um passa pela
// mesma troca do Vue e vai para a pasta temporária, sem a «?v=».
const preparar = (texto) => texto
  .replace(/^import .*?from "\.\/vendor\/vue\.esm-browser\.prod\.js";/m, VUE)
  .replace(/from "\.\/([\w-]+\.js)(\?[^"]*)?";/g, (_, nome) => {
    if (!fs.existsSync(path.join(tmpDir, nome))) {
      fs.writeFileSync(path.join(tmpDir, nome), "");   // reserva (evita ciclos)
      fs.writeFileSync(path.join(tmpDir, nome), preparar(fs.readFileSync(path.join(pasta, nome), "utf8")));
    }
    return `from "./${nome}";`;
  });
let src = preparar(fs.readFileSync(fonte, "utf8"));
globalThis.window = { addEventListener() {}, innerWidth: 1400 };
globalThis.document = { documentElement: { dataset: {} }, querySelector() {}, querySelectorAll() { return []; }, getElementById() { return null; }, addEventListener() {}, removeEventListener() {} };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = () => 0;
globalThis.localStorage = { getItem() { return null; }, setItem() {} };
globalThis.matchMedia = () => ({ matches: false });
globalThis.location = { hash: "" };
const tmp = path.join(tmpDir, "orbit-interface-verificar.mjs");
fs.writeFileSync(tmp, src);
await import(tmp);
console.log("interface /orbit: carrega sem erros");
