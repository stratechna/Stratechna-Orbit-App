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

07-12-2026 (ficha «Produto», §12 do plano, D15): também as imagens (a 1.ª é a principal), a marca do fabricante, o peso e
as medidas; e a categoria da loja (`mudar_categoria`), que no importador é uma por produto, com o id da loja, e é
aplicada logo na loja. As etiquetas ficam na camada manual do Orbit (o importador não as corrige à mão).
"""
from __future__ import annotations

import hashlib
import hmac
import json
from urllib.parse import urlparse

import frappe

from orbit.enderecos import para
from orbit.inventario.manuais import CAMPO, CAMPOS as CAMPOS_MANUAIS, _norm, lista

# campo da ficha → campo do produto no importador
MAPA = {"item_name": "titulo", "description": "descricao", "orbit_descricao_curta": "descricao_curta",
        "orbit_fabricante": "marca", "weight_per_unit": "peso", "orbit_comprimento": "comprimento",
        "orbit_largura": "largura", "orbit_altura": "altura", "orbit_imagens": "imagens"}


def do_importador(chave) -> bool:
    """10-12-2026: só as chaves «<fornecedor_id>:<ref>» são produtos do importador. Os artigos que vieram de um site da
    marca («site-jfusados:14689») têm chave mas não têm produto no importador — o portal recusa-os (400 «chave»)."""
    f, _, ref = str(chave or "").partition(":")
    return f.isdigit() and bool(ref)


def _absoluto(u: str) -> str:
    u = (u or "").strip()
    return frappe.utils.get_url(u) if u.startswith("/files/") else u


def _para_importador(campo: str, v) -> dict:
    """{campo do importador: valor} — as imagens são dois campos (principal + secundárias)."""
    if campo == "orbit_imagens":
        imgs = [_absoluto(x) for x in str(v or "").splitlines() if x.strip()]
        return {"imagem_url": imgs[0] if imgs else None, "imagens_secundarias": imgs[1:]}
    if campo in ("weight_per_unit", "orbit_comprimento", "orbit_largura", "orbit_altura"):
        return {MAPA[campo]: (f"{float(v):g}" if v else None)}
    return {MAPA[campo]: v or ""}


def _devolver(campos) -> list:
    out = []
    for c in campos:
        out += ["imagem_url", "imagens_secundarias"] if c == "orbit_imagens" else [MAPA[c]]
    return out


def _do_feed_valor(campo: str, feed: dict):
    if campo == "orbit_imagens":
        return "\n".join([u for u in [feed.get("imagem_url")] + list(feed.get("imagens_secundarias") or []) if u])
    return feed.get(MAPA[campo])


def _base():
    url = frappe.conf.get("orbit_portal_url") or (frappe.conf.get("orbit_portal_tempo_url") or "").split("/api/")[0]
    return (url or "").rstrip("/"), frappe.conf.get("orbit_portal_segredo")


def enviar(chave: str, campos: dict | None = None, devolver: list | None = None, quem: str | None = None,
           ensaio: bool = False, categoria: dict | None = None, rota: str = "correcao") -> dict:
    """Manda ao portal. Devolve a resposta; levanta erro se o portal recusar."""
    base, seg = _base()
    if not base or not seg:
        return {"ok": False, "motivo": "Este Orbit não está ligado ao portal (sem segredo — cópia de ensaio?)."}
    import requests
    d = {"site": frappe.local.site, "host": urlparse(frappe.utils.get_url()).hostname,
         "quem": quem or frappe.session.user, "chave": chave, "campos": campos or {},
         "devolver": devolver or [], "ensaio": bool(ensaio)}
    if categoria:
        d["categoria"] = categoria
    corpo = json.dumps(d, ensure_ascii=False, default=str).encode()
    r = requests.post(f"{base}/api/v1/orbit/importador/{rota}", data=corpo, timeout=30,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
    if r.status_code >= 300:
        raise frappe.ValidationError(f"O importador recusou ({r.status_code}): {r.text[:300]}")
    return r.json()


def enviar_precos(itens: list, quem: str | None = None, ensaio: bool = False) -> dict:
    """09-12-2026 (folha «Alteração de preços em massa»): preços fixados por produto no importador.
    itens = [{"chave": "<fid>:<ref>", "precos": {"custo"|"pvp"|"regular"|"promocional": valor | None}}]."""
    base, seg = _base()
    if not base or not seg:
        return {"ok": False, "motivo": "Este Orbit não está ligado ao portal (sem segredo — cópia de ensaio?)."}
    import requests
    d = {"site": frappe.local.site, "host": urlparse(frappe.utils.get_url()).hostname,
         "quem": quem or frappe.session.user, "itens": itens, "ensaio": bool(ensaio)}
    corpo = json.dumps(d, ensure_ascii=False, default=str).encode()
    r = requests.post(f"{base}/api/v1/orbit/importador/precos", data=corpo, timeout=120,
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
    if doc.flags.get("orbit_espelho") or not do_importador(doc.get("orbit_chave_importador")) \
            or not doc.meta.has_field(CAMPO):
        return
    antes = doc.get_doc_before_save()
    if not antes:
        return
    agora, eram = lista(doc), lista(antes)
    campos = {}
    for c in MAPA:
        if c in agora and _norm(c, doc.get(c)) != _norm(c, antes.get(c)):
            campos.update(_para_importador(c, doc.get(c)))
    devolver = _devolver([c for c in MAPA if c in eram and c not in agora])
    if campos or devolver:
        frappe.enqueue("orbit.inventario.correcoes_importador._trabalho", queue="short", enqueue_after_commit=True,
                       item=doc.name, chave=doc.orbit_chave_importador, campos=campos, devolver=devolver,
                       quem=frappe.session.user)


def _trabalho(item: str, chave: str, campos: dict, devolver: list, quem: str, categoria: dict | None = None):
    try:
        r = enviar(chave, campos, devolver, quem, categoria=categoria)
    except Exception:
        frappe.log_error(title=f"Orbit → importador: {item}", message=frappe.get_traceback())
        from orbit.avisos_erros import avisar   # 09-12-2026 (F3)
        avisar("importador:envio", "Correcções do Orbit para o importador: o envio falhou",
               f"Artigo {item}: {frappe.get_traceback()[-600:]}", para("Item", item), "importador")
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
    recusados = []
    for it in itens:
        if not do_importador(it.orbit_chave_importador):
            continue
        feed = _do_feed(it)
        campos = {}
        for c in lista(it):
            if c in MAPA and _norm(c, it.get(c)) != _norm(c, _do_feed_valor(c, feed)):
                campos.update(_para_importador(c, it.get(c)))
        if not campos:
            continue
        try:
            enviar(it.orbit_chave_importador, campos, quem="orbit:periodico")
        except Exception as e:
            frappe.log_error(title=f"Orbit → importador (periódico): {it.name}", message=frappe.get_traceback())
            if "recusou (4" in str(e):
                recusados.append(f"{it.name}: {str(e)[:200]}")
                continue   # 10-12-2026: um artigo recusado não pára os outros
            from orbit.avisos_erros import avisar   # 09-12-2026 (F3)
            avisar("importador:envio", "Correcções do Orbit para o importador: o envio falhou",
                   f"Artigo {it.name}: {frappe.get_traceback()[-600:]}", para("Item", it.name), "importador")
            break   # portal em baixo: tenta-se na hora seguinte
    if recusados:
        from orbit.avisos_erros import avisar
        avisar("importador:recusados", f"Correcções do Orbit para o importador: {len(recusados)} artigo(s) recusado(s)",
               "\n".join(recusados[:20]), para("Item"), "importador")


@frappe.whitelist()
def devolver_ao_importador(item: str, campos: str | list | None = None):
    """Botão «Devolver ao importador» da ficha: tira os campos da lista manual (todos, se nenhum for dito)."""
    doc = frappe.get_doc("Item", item)
    doc.check_permission("write")
    if isinstance(campos, str):
        campos = json.loads(campos) if campos.strip().startswith("[") else [campos]
    sairam = lista(doc) & set(campos or list(MAPA) + ["orbit_categorias_loja", "orbit_tags_loja"])
    ficam = lista(doc) - sairam
    doc.set(CAMPO, "\n".join(c for c in lista(doc) if c in ficam))
    # repõe já na ficha o valor do feed que o Orbit guarda (se a edição nunca chegou ao importador, o espelho não
    # voltaria a escrever o campo: a assinatura do produto não mudou)
    feed = _do_feed(doc)
    if feed:
        from frappe.utils import flt
        for c in sairam:
            if c == "orbit_categorias_loja":
                v = "\n".join(feed.get("categorias_loja") or [])
            elif c == "orbit_tags_loja":
                v = "\n".join(feed.get("tags_loja") or [])
            else:
                v = _do_feed_valor(c, feed)
            if c in ("weight_per_unit", "orbit_comprimento", "orbit_largura", "orbit_altura"):
                v = flt(v)
            elif c == "orbit_fabricante":
                from orbit.inventario.espelho import _fabricante
                v = _fabricante(v or "", {}) or None
            elif c == "description":
                from orbit.inventario.espelho import sem_ref_inicial
                v = sem_ref_inicial(v) or feed.get("titulo") or ""
            elif c == "orbit_imagens" and v:
                prim = v.splitlines()[0]
                local = {l.split("\t")[0]: l.split("\t")[1] for l in (doc.get("orbit_imagens_locais") or "").splitlines()
                         if "\t" in l and l.split("\t")[1] not in ("", "-")}
                doc.image = local.get(prim) or prim
            doc.set(c, v)
        doc.flags.orbit_devolvidos = sairam
    doc.save()   # on_update manda o «devolver» ao portal
    return {"ok": True, "manuais": sorted(ficam)}


@frappe.whitelist(methods=["POST"])
def mudar_categoria(item: str, id: int, nome: str):
    """Categoria da loja escolhida na ficha: fica na ficha (camada manual) e vai ao importador, que a aplica na loja."""
    doc = frappe.get_doc("Item", item)
    doc.check_permission("write")
    if not do_importador(doc.get("orbit_chave_importador")):
        frappe.throw("Este artigo não vem do importador.")
    r = enviar(doc.orbit_chave_importador, categoria={"id": int(id), "nome": nome})
    if r.get("ok") is False:
        frappe.throw(r.get("motivo") or "O portal não respondeu.")
    marcados = lista(doc) | {"orbit_categorias_loja"}
    frappe.db.set_value("Item", doc.name, {"orbit_categorias_loja": nome,
                                           CAMPO: "\n".join(c for c in CAMPOS_MANUAIS if c in marcados)})
    return {"ok": True, "aviso": r.get("aviso") or ""}
