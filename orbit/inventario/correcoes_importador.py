"""O que se muda no Orbit volta ao importador do portal (07-12-2026, docs/PLANO-BACKEND-LOJA-ORBIT.md §6.0, D16
confirmada pelo Vítor: «Sim, por esse caminho»).

O importador é o centro: dele saem a Sync3 para o WooCommerce e o espelho para o Orbit. Quando uma pessoa muda o nome,
a descrição ou a descrição curta de um artigo que vem do importador (`orbit_chave_importador`), a mudança vai ao
portal como edição manual do produto (`POST /api/v1/orbit/importador/correcao`, origem «orbit»): entra no feed final,
chega à loja e nenhuma volta automática a repõe. O espelho devolve-a ao Orbit já como parte do feed.

Tirar um campo de «Editado à mão no Orbit» (`orbit_campos_manuais`) = «Devolver ao importador»: o portal fecha a
edição e repõe o valor que o feed tinha.

Se o portal não responder, nada se perde: de hora a hora `periodico` volta a mandar os campos manuais que ainda não
estão no feed (comparando com `orbit_dados_loja`, a cópia do produto que o espelho guarda).

Categorias e etiquetas ainda não vão por aqui (o importador corrige uma categoria por produto, noutra tabela) — ficam
na camada manual do Orbit (manuais.py); B2 do plano.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from urllib.parse import urlparse

import frappe

from orbit.inventario.manuais import CAMPO, _norm, lista

# campo da ficha → campo do produto no importador
MAPA = {"item_name": "titulo", "description": "descricao", "orbit_descricao_curta": "descricao_curta"}


def _base():
    url = frappe.conf.get("orbit_portal_url") or (frappe.conf.get("orbit_portal_tempo_url") or "").split("/api/")[0]
    return (url or "").rstrip("/"), frappe.conf.get("orbit_portal_segredo")


def enviar(chave: str, campos: dict | None = None, devolver: list | None = None, quem: str | None = None,
           ensaio: bool = False) -> dict:
    """Manda ao portal. Devolve a resposta; levanta erro se o portal recusar."""
    base, seg = _base()
    if not base or not seg:
        return {"ok": False, "motivo": "Este Orbit não está ligado ao portal (sem segredo — cópia de ensaio?)."}
    import requests
    corpo = json.dumps({"site": frappe.local.site, "host": urlparse(frappe.utils.get_url()).hostname,
                        "quem": quem or frappe.session.user, "chave": chave, "campos": campos or {},
                        "devolver": devolver or [], "ensaio": bool(ensaio)}, ensure_ascii=False, default=str).encode()
    r = requests.post(f"{base}/api/v1/orbit/importador/correcao", data=corpo, timeout=30,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
    if r.status_code >= 300:
        raise frappe.ValidationError(f"O importador recusou ({r.status_code}): {r.text[:300]}")
    return r.json()


def _do_feed(doc) -> dict:
    try:
        return json.loads(doc.get("orbit_dados_loja") or "{}")
    except ValueError:
        return {}


def depois_de_gravar(doc, method=None):
    """Item.on_update: manda ao importador os campos que uma pessoa mudou e devolve os que saíram da lista manual."""
    if doc.flags.get("orbit_espelho") or not doc.get("orbit_chave_importador") or not doc.meta.has_field(CAMPO):
        return
    antes = doc.get_doc_before_save()
    if not antes:
        return
    agora, eram = lista(doc), lista(antes)
    campos = {MAPA[c]: doc.get(c) or "" for c in MAPA
              if c in agora and _norm(c, doc.get(c)) != _norm(c, antes.get(c))}
    devolver = [MAPA[c] for c in MAPA if c in eram and c not in agora]
    if campos or devolver:
        frappe.enqueue("orbit.inventario.correcoes_importador._trabalho", queue="short", enqueue_after_commit=True,
                       item=doc.name, chave=doc.orbit_chave_importador, campos=campos, devolver=devolver,
                       quem=frappe.session.user)


def _trabalho(item: str, chave: str, campos: dict, devolver: list, quem: str):
    try:
        r = enviar(chave, campos, devolver, quem)
    except Exception:
        frappe.log_error(title=f"Orbit → importador: {item}", message=frappe.get_traceback())
        return   # o periódico volta a tentar os campos; o «devolver» tenta-se outra vez ao gravar
    if r.get("ok") is False:
        frappe.logger("orbit").info(f"orbit→importador {item}: {r.get('motivo')}")


def periodico():
    """De hora a hora: os campos manuais que ainda não estão no feed voltam a ir (o portal falhou ou estava em baixo)."""
    base, seg = _base()
    if not base or not seg or not frappe.db.has_column("Item", CAMPO):
        return
    itens = frappe.get_all("Item", filters={CAMPO: ["is", "set"], "orbit_chave_importador": ["is", "set"]},
                           fields=["name", "orbit_chave_importador", CAMPO, "orbit_dados_loja", *MAPA], limit_page_length=0)
    for it in itens:
        feed = _do_feed(it)
        campos = {MAPA[c]: it.get(c) or "" for c in lista(it) if c in MAPA
                  and _norm(c, it.get(c)) != _norm(c, feed.get(MAPA[c]))}
        if not campos:
            continue
        try:
            enviar(it.orbit_chave_importador, campos, quem="orbit:periodico")
        except Exception:
            frappe.log_error(title=f"Orbit → importador (periódico): {it.name}", message=frappe.get_traceback())
            break   # portal em baixo: tenta-se na hora seguinte


@frappe.whitelist()
def devolver_ao_importador(item: str, campos: str | list | None = None):
    """Botão «Devolver ao importador» da ficha: tira os campos da lista manual (todos, se nenhum for dito)."""
    doc = frappe.get_doc("Item", item)
    doc.check_permission("write")
    if isinstance(campos, str):
        campos = json.loads(campos) if campos.strip().startswith("[") else [campos]
    ficam = lista(doc) - set(campos or MAPA)
    doc.set(CAMPO, "\n".join(c for c in lista(doc) if c in ficam))
    doc.save()   # on_update manda o «devolver» ao portal
    return {"ok": True, "manuais": sorted(ficam)}
