"""Imagens dos artigos guardadas no próprio Orbit (pedido do Vítor a 04-12-2026).

Os artigos vindos do importador e da «Procurar na internet» traziam a imagem como endereço do site do
fornecedor (arnox.jfusados.com, shop.fimargroup.it, …). Quando esse site cai — a 04-12 o da Arnox —, os
orçamentos e o PDF ficam sem imagem. Aqui a imagem principal (`Item.image`) é descarregada uma vez, reduzida
se for muito grande e guardada como ficheiro público do artigo (/files/…); o artigo e as linhas dos orçamentos
que tinham o endereço antigo passam ao ficheiro local. O espelho do inventário já não troca uma imagem /files/.

Um site que não responde não trava os outros: o artigo fica marcado em cache e tenta-se de novo 6 h depois.
"""
import io
import os
import re
import time
from urllib.parse import urlparse, unquote

import frappe
import requests

MAX_LADO = 1600            # px; maiores são reduzidas
MAX_BYTES = 15 * 1024 * 1024
ESPERA_FALHA = 6 * 3600    # s até tentar outra vez um artigo cuja imagem falhou
ESPERA_SITE = 3600         # s em que um site que não responde fica de lado (todos os artigos dele)
ORCAMENTO_S = 20 * 60      # tempo máximo de cada passagem horária por site
_UA = "Mozilla/5.0 (Orbit; imagens dos artigos)"


def _externa(url):
    return bool(url) and url.startswith(("http://", "https://")) and urlparse(url).netloc not in (frappe.local.site, "")


def _nome(url, codigo, ext):
    base = os.path.basename(unquote(urlparse(url).path)) or "imagem"
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(base)[0])[:60].strip("-.") or "imagem"
    cod = re.sub(r"[^A-Za-z0-9_-]+", "-", codigo)[:40]
    return f"{cod}-{base}.{ext}"


def _descarregar(url):
    r = requests.get(url, timeout=(8, 25), headers={"User-Agent": _UA, "Accept": "image/*"}, stream=True)
    r.raise_for_status()
    tipo = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    dados = b""
    for bloco in r.iter_content(256 * 1024):
        dados += bloco
        if len(dados) > MAX_BYTES:
            raise ValueError("imagem demasiado grande")
    if not dados:
        raise ValueError("resposta vazia")
    return dados, tipo


def _preparar(dados, tipo):
    """(bytes, extensão). Reduz as maiores que MAX_LADO; SVG e GIF ficam como estão."""
    if tipo == "image/svg+xml" or dados[:5] == b"<?xml" or b"<svg" in dados[:400]:
        return dados, "svg"
    from PIL import Image
    im = Image.open(io.BytesIO(dados))
    fmt = (im.format or "").upper()
    if fmt == "GIF":
        return dados, "gif"
    ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(fmt)
    if not ext:
        raise ValueError(f"formato não suportado: {fmt or tipo}")
    if max(im.size) <= MAX_LADO:
        return dados, ext
    im.thumbnail((MAX_LADO, MAX_LADO))
    out = io.BytesIO()
    if fmt == "JPEG":
        im.convert("RGB").save(out, "JPEG", quality=86, optimize=True)
    else:
        im.save(out, fmt)
    return out.getvalue(), ext


def localizar_artigo(codigo, url=None):
    """Guarda a imagem principal do artigo no Orbit. Devolve o /files/… ou None (sem nada a fazer ou falhou)."""
    url = url or frappe.db.get_value("Item", codigo, "image")
    if not _externa(url):
        return None
    chave = f"orbit:img-falha:{codigo}"
    host = urlparse(url).netloc
    if frappe.cache().get_value(chave) or frappe.cache().get_value(f"orbit:img-site-falha:{host}"):
        return None
    try:
        dados, tipo = _descarregar(url)
        dados, ext = _preparar(dados, tipo)
    except (requests.ConnectionError, requests.Timeout) as e:
        # o site não responde (a 04-12 o da Arnox): não se esperam 8 s por cada artigo dele
        frappe.cache().set_value(f"orbit:img-site-falha:{host}", str(e)[:200], expires_in_sec=ESPERA_SITE)
        return None
    except Exception as e:
        frappe.cache().set_value(chave, str(e)[:200], expires_in_sec=ESPERA_FALHA)
        return None
    f = frappe.get_doc({"doctype": "File", "file_name": _nome(url, codigo, ext), "content": dados, "is_private": 0,
                        "attached_to_doctype": "Item", "attached_to_name": codigo, "attached_to_field": "image"})
    f.flags.ignore_permissions = True
    f.insert(ignore_permissions=True)
    local = f.file_url
    # sem mexer no «modified»: o espelho compara artigos e o histórico não precisa desta troca
    frappe.db.set_value("Item", codigo, "image", local, update_modified=False)
    frappe.db.sql("update `tabQuotation Item` set image=%s where item_code=%s and image=%s", (local, codigo, url))
    for dt in ("Sales Order Item", "Sales Invoice Item", "Delivery Note Item", "Purchase Order Item"):
        if frappe.db.has_column(dt, "image"):
            frappe.db.sql(f"update `tab{dt}` set image=%s where item_code=%s and image=%s", (local, codigo, url))
    return local


def _pendentes(limite):
    """Primeiro os artigos que estão em orçamentos, depois os outros."""
    em_orc = frappe.db.sql("""select distinct i.name, i.image from tabItem i join `tabQuotation Item` q on q.item_code=i.name
        where i.image like 'http%%' order by i.modified desc limit %s""", limite)
    resto = frappe.db.sql("""select name, image from tabItem where image like 'http%%' and disabled=0
        order by modified desc limit %s""", limite * 3)
    vistos, out = set(), []
    for nome, img in list(em_orc) + list(resto):
        if nome not in vistos:
            vistos.add(nome); out.append((nome, img))
    return out


def passagem(limite=3000, segundos=ORCAMENTO_S):
    """Uma passagem por este site: copia até `limite` imagens em `segundos`. Devolve contagens."""
    ini = time.time()
    ok = falhas = 0
    for nome, img in _pendentes(limite):
        if time.time() - ini > segundos:
            break
        if not _externa(img) or frappe.cache().get_value(f"orbit:img-falha:{nome}") \
                or frappe.cache().get_value(f"orbit:img-site-falha:{urlparse(img).netloc}"):
            continue
        try:
            if localizar_artigo(nome, img):
                ok += 1
            else:
                falhas += 1
        except Exception:
            falhas += 1
            frappe.db.rollback()
            frappe.log_error(frappe.get_traceback(), f"Imagem do artigo {nome}")
            continue
        if (ok + falhas) % 50 == 0:
            frappe.db.commit()
    frappe.db.commit()
    falta = frappe.db.sql("select count(*) from tabItem where image like 'http%%'")[0][0]
    return {"copiadas": ok, "falhadas": falhas, "ainda_externas": falta}


def periodico():
    """De hora a hora (hooks): uma passagem limitada no tempo, em segundo plano."""
    if not frappe.db.sql("select 1 from tabItem where image like 'http%%' limit 1"):
        return
    frappe.enqueue("orbit.inventario.imagens.passagem", queue="long", timeout=ORCAMENTO_S + 600,
                   job_id=f"orbit-imagens-{frappe.conf.db_name}", deduplicate=True)


def depois_de_gravar(doc, method=None):
    """Artigo criado ou com imagem nova vinda de fora: copia já, em segundo plano."""
    if _externa(doc.get("image")) and doc.has_value_changed("image"):
        frappe.enqueue("orbit.inventario.imagens.localizar_artigo", queue="short", enqueue_after_commit=True,
                       codigo=doc.name, url=doc.image)
