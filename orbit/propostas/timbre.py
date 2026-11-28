"""Papel timbrado nos PDF das propostas (28-11-2026, docs/PLANO-FUNIL-UNICO-ORCAMENTOS.md U3).

Com «Aspecto = Papel timbrado» na marca, o modelo `proposta.html` sai sem faixas, com as margens da área livre, e
leva no HTML `data-orbit-timbre="<ficheiro>"`. Aqui, sem mudar o código do Frappe, embrulha-se
`frappe.utils.pdf.get_pdf` — o ponto por onde passam o botão de PDF, os anexos de email e o /orbit — para assentar
cada página gerada sobre a imagem do timbre (o wkhtmltopdf não repete um fundo de página inteira de forma fiável).

O HTML sem a marca segue tal e qual: os outros documentos e as marcas com «Faixas da marca» não mudam.
Aplicado em `before_request` e `before_job` (como `orbit.remendo_enviados`), uma vez por processo.
"""
from __future__ import annotations

import io
import os
import re

import frappe

_FEITO = False
_MARCA = re.compile(r'data-orbit-timbre="([^"]+)"')
_PROPOSTA = "data-orbit-proposta"
_CACHE: dict = {}


def _pagina_timbre(caminho: str):
    """A imagem como página PDF A4 (595 × 842 pt), guardada por ficheiro e data de alteração."""
    chave = (caminho, os.path.getmtime(caminho))
    if chave not in _CACHE:
        from PIL import Image
        from pypdf import PdfReader
        img = Image.open(caminho).convert("RGB")
        # a resolução que dá exactamente 210 mm de largura; a altura acompanha (o timbre é A4)
        res = img.width / (210 / 25.4)
        buf = io.BytesIO()
        img.save(buf, format="PDF", resolution=res)
        _CACHE.clear()
        _CACHE[chave] = buf.getvalue()
    from pypdf import PdfReader
    return PdfReader(io.BytesIO(_CACHE[chave])).pages[0]


def assentar(pdf: bytes, caminho: str) -> bytes:
    """Cada página do PDF passa a ter o timbre por baixo (página do timbre + conteúdo por cima)."""
    from pypdf import PdfReader, PdfWriter, Transformation
    leitor = PdfReader(io.BytesIO(pdf))
    escritor = PdfWriter()
    for pagina in leitor.pages:
        base = escritor.add_blank_page(width=float(pagina.mediabox.width), height=float(pagina.mediabox.height))
        fundo = _pagina_timbre(caminho)
        sx = float(pagina.mediabox.width) / float(fundo.mediabox.width)
        sy = float(pagina.mediabox.height) / float(fundo.mediabox.height)
        base.merge_transformed_page(fundo, Transformation().scale(sx, sy))
        base.merge_page(pagina)
    out = io.BytesIO()
    escritor.write(out)
    return out.getvalue()


def _linhas(pagina) -> set:
    """As linhas de texto de uma página, sem algarismos (o «02 / 03» da numeração não conta)."""
    return {re.sub(r"\d+", "", l).strip() for l in (pagina.extract_text() or "").splitlines()} - {""}


def tirar_paginas_vazias(pdf: bytes) -> bytes:
    """O wkhtmltopdf deixa uma página final só com o cabeçalho e o rodapé quando o fim da proposta (totais, condições,
    assinaturas — que vão sempre juntos) acaba encostado ao fundo da página (visto a 28-11 com 4 e com 12 linhas, nos
    dois aspectos). Uma página final cujas linhas estão todas na 1.ª página (cabeçalho e rodapé) sai. Sem página a
    tirar, o PDF fica tal e qual."""
    from pypdf import PdfReader, PdfWriter
    leitor = PdfReader(io.BytesIO(pdf))
    n = len(leitor.pages)
    if n < 2:
        return pdf
    primeira = _linhas(leitor.pages[0])
    fim = n
    while fim > 1 and _linhas(leitor.pages[fim - 1]) <= primeira:
        fim -= 1
    if fim == n:
        return pdf
    escritor = PdfWriter()
    for i in range(fim):
        escritor.add_page(leitor.pages[i])
    out = io.BytesIO()
    escritor.write(out)
    return out.getvalue()


def aplicar():
    global _FEITO
    if _FEITO:
        return
    try:
        from frappe.utils import pdf as P
    except Exception:
        return
    original = getattr(P.get_pdf, "_orbit_original", None) or P.get_pdf

    def get_pdf(html, options=None, output=None, *args, **kwargs):
        if _PROPOSTA not in (html or ""):
            return original(html, options, output, *args, **kwargs)
        m = _MARCA.search(html or "")
        caminho = m.group(1) if m else None
        if caminho and (not os.path.exists(caminho) or not caminho.startswith(frappe.get_site_path())):
            caminho = None
        dados = original(html, options, None, *args, **kwargs)
        try:
            dados = tirar_paginas_vazias(dados)
            if caminho:
                dados = assentar(dados, caminho)
        except Exception:
            frappe.log_error(title="orbit.propostas.timbre")
        if output is not None:
            from pypdf import PdfReader
            output.append_pages_from_reader(PdfReader(io.BytesIO(dados)))
            return output
        return dados

    get_pdf._orbit_original = original
    P.get_pdf = get_pdf
    # quem já importou a função pelo nome (`from frappe.utils.pdf import get_pdf` no topo: print_format, email_body…)
    # também passa por aqui
    import sys
    for nome, mod in list(sys.modules.items()):
        if mod is not None and nome.startswith(("frappe.", "erpnext.", "orbit.")) and getattr(mod, "get_pdf", None) is original:
            try:
                mod.get_pdf = get_pdf
            except Exception:
                pass
    _FEITO = True
