"""Cópias de ensaio de um tenant (04-12-2026, pedido do Vítor: «uma cópia do tenant da JF só para testes»).

Uma cópia de ensaio tem `orbit_ensaio: 1` no site_config (ex.: ensaio.orbit.shopinox.eu, copiado de orbit.shopinox.eu).
Aqui só se trata do aviso visível: uma etiqueta vermelha fixa em baixo, ao centro, e «[ENSAIO]» no título do separador,
em todas as apps do tenant (pela barra de apps, que todas carregam) e no /orbit. Nos tenants verdadeiros não sai nada.
O resto do isolamento (agendador em pausa, emails mudos, contas de email e canal de venda desligados, sem segredos do
portal/Docs/Chat/IA, fora das tarefas do Apps02) está em docs/ENSAIO-ORBIT-JF.md.
"""
from __future__ import annotations

import json

import frappe


def ligado() -> bool:
    return bool(frappe.conf.get("orbit_ensaio"))


def faixa_js() -> str:
    if not ligado():
        return ""
    de = frappe.conf.get("orbit_ensaio_de") or "o Orbit verdadeiro"
    texto = f"ENSAIO · cópia de {de} — nada sai daqui"
    return r"""
(function () {
  if (window.__orbitEnsaio) { return; }
  window.__orbitEnsaio = true;
  var T = %s;
  function por() {
    if (!document.body) { return setTimeout(por, 50); }
    if (document.getElementById('orbit-ensaio')) { return; }
    var d = document.createElement('div');
    d.id = 'orbit-ensaio'; d.textContent = T; d.title = T;
    d.setAttribute('style', 'position:fixed;left:50%%;bottom:8px;transform:translateX(-50%%);z-index:2147483646;' +
      'background:#b20009;color:#fff;font:600 11.5px/1.3 "DM Sans",system-ui,sans-serif;padding:5px 12px;border-radius:999px;' +
      'box-shadow:0 2px 10px rgba(0,0,0,.25);pointer-events:none;max-width:calc(100vw - 140px);white-space:nowrap;' +
      'overflow:hidden;text-overflow:ellipsis;letter-spacing:.02em');
    document.body.appendChild(d);
  }
  function titulo() { if (document.title.indexOf('[ENSAIO]') !== 0) { document.title = '[ENSAIO] ' + document.title; } }
  por(); titulo(); setInterval(titulo, 2000);
})();
""" % json.dumps(texto, ensure_ascii=False)
