"""A mensagem de uma campanha para um destinatário: assunto, HTML e cabeçalhos.

Os cabeçalhos de remoção num clique (`List-Unsubscribe` + `List-Unsubscribe-Post`,
RFC 8058) são exigência da Google e da Yahoo para quem envia em volume. O Frappe
não os sabe pôr: o `email_headers` do `frappe.sendmail` acrescenta «X-» a
qualquer nome que não comece por «X-» (`EMail.add_headers`), e
`X-List-Unsubscribe` não serve a ninguém. Por isso entram directamente na
mensagem já guardada na fila (`acrescentar_cabecalhos`), que é texto MIME com os
cabeçalhos antes da primeira linha em branco.
"""

import json
import re

import frappe
from frappe.utils import cint, get_url

from orbit.marketing import imagens, modelos

MOTIVO = {
    "consentimento": "Recebe este email porque aceitou receber as nossas comunicações.",
    "cliente": "Recebe este email porque é nosso cliente.",
    "b2b": "Recebe este email na qualidade de contacto profissional da sua empresa.",
}


def definicoes():
    return frappe.get_cached_doc("Definicoes de Marketing")


def identidade(d=None, marca: str | None = None, dominio: str | None = None) -> dict:
    d = d or definicoes()

    def _json(v):
        try:
            return json.loads(v) if v else {}
        except ValueError:
            return {}
    ident = {"nome": d.marca_nome or "",
             "logotipos": {"claro": d.logo_url} if d.logo_url else {},
             "cores": {k: v for k, v in (("primaria", d.cor_primaria), ("acento", d.cor_acento)) if v},
             "fontes": {k: v for k, v in (("titulos", d.fonte_titulos), ("texto", d.fonte_texto)) if v},
             "redes": _json(d.redes), "contactos": _json(d.contactos)}
    out = _da_marca(ident, marca, d, (dominio or "").strip().lower().removeprefix("https://").removeprefix("www.").strip("/") or None)
    return _cor_dos_emails(out, marca)


def _cor_dos_emails(ident: dict, marca: str | None) -> dict:
    """04-12-2026: a «Cor principal nos emails» da Marca, quando preenchida, manda nas newsletters dessa marca."""
    if marca and frappe.db.exists("Brand", marca) and frappe.get_meta("Brand").has_field("orbit_cor_email"):
        cor = frappe.db.get_value("Brand", marca, "orbit_cor_email")
        if cor and re.match(r"^#[0-9a-fA-F]{6}$", cor.strip()):
            ident = {**ident, "cores": {**(ident.get("cores") or {}), "primaria": cor.strip()}}
    return ident


def _norm(t: str | None) -> str:
    return re.sub(r"[\s\-_.]", "", (t or "").lower())


def marcas_portal(d=None) -> list[dict]:
    """03-12-2026: a identidade de cada site da conta (e, nas contas da casa, dos sites das outras contas da casa),
    enviada pelo portal nas definições — logótipos, cores, tipos de letra, redes e contactos. Uma entrada por site."""
    d = d or definicoes()
    try:
        v = json.loads(d.get("marcas") or "[]")
    except ValueError:
        return []
    return [m for m in v if isinstance(m, dict) and m.get("dominio")] if isinstance(v, list) else []


def _primeiro(dominio: str | None) -> str:
    return _norm((dominio or "").lower().removeprefix("www.").split(".")[0])


def marca_do_dominio(dominio: str, nome: str | None = None) -> str | None:
    """A Marca (Brand) deste tenant a que um site pertence: a que tem o nome da identidade do site, senão a que
    aparece no início do domínio (arnox.jfusados.com → Arnox), senão em qualquer parte dele (stratechna.com)."""
    marcas = [b for b in frappe.get_all("Brand", pluck="name") if _norm(b)]
    if nome:
        b = next((b for b in marcas if _norm(b) == _norm(nome)), None)
        if b:
            return b
    for alvo in (_primeiro(dominio), _norm(dominio)):
        for b in sorted(marcas, key=len, reverse=True):
            if _norm(b) in alvo:
                return b
    return None


def entrada_da_marca(marca: str | None, d=None, dominio: str | None = None) -> dict | None:
    """A identidade do portal para uma marca: a do site pedido, senão o primeiro site cujo domínio tem o nome da marca,
    senão o site cuja identidade tem esse nome."""
    lista = marcas_portal(d)
    if dominio:
        e = next((m for m in lista if m["dominio"] == dominio), None)
        if e:
            return e
    n = _norm(marca)
    if not n:
        return None
    return (next((m for m in lista if _norm(m.get("nome")) == n), None)
            or next((m for m in lista if n in _primeiro(m["dominio"])), None)
            or next((m for m in lista if n in _norm(m["dominio"])), None))


def identidade_do_site(dominio: str, d=None) -> dict:
    """A identidade com que se desenha um email de um site (galeria de modelos por marca)."""
    d = d or definicoes()
    e = entrada_da_marca(None, d, dominio)
    marca = marca_do_dominio(dominio, (e or {}).get("nome"))
    ident = identidade(d)
    if marca and frappe.db.exists("Brand", marca):
        return _cor_dos_emails(_da_marca(ident, marca, d, dominio, forcar=True), marca)
    return _com_entrada(ident, e, e.get("nome") or ident.get("nome")) if e else ident


def _com_entrada(ident: dict, e: dict, nome: str) -> dict:
    return {**ident, "nome": nome, "logotipos": dict(e.get("logotipos") or {}),
            "cores": dict(e.get("cores") or ident.get("cores") or {}),
            "fontes": dict(e.get("fontes") or ident.get("fontes") or {}),
            "redes": dict(e.get("redes") or ident.get("redes") or {}),
            "contactos": {**(ident.get("contactos") or {}), **(e.get("contactos") or {})}}


def _da_marca(ident: dict, marca: str | None, d=None, dominio: str | None = None, forcar: bool = False) -> dict:
    """29-11-2026 (listas separadas): numa conta com várias marcas, a campanha de uma marca desenha-se com a cara
    DESSA marca — nome, logótipo e cor da ficha da Marca (os mesmos das propostas) e os contactos dela. O que a
    marca não tiver preenchido fica o das Definições; a identificação legal do remetente é sempre a das Definições."""
    if not marca or not frappe.db.exists("Brand", marca):
        return ident
    if not forcar and len(frappe.get_all("Brand", pluck="name", limit=2)) < 2:
        return ident   # uma só marca: as Definições já são dela
    if not forcar and (ident.get("nome") or "").strip().lower() == marca.strip().lower():
        return ident   # a marca das Definições (a identidade do portal) fica como está
    b = frappe.get_cached_doc("Brand", marca)
    # 03-12-2026: com a identidade do site no portal (logótipo, cor principal e de destaque), é essa que vale — a
    # cor da ficha da Marca é a das propostas e não chega para um email (faltava o destaque e o logótipo).
    e = entrada_da_marca(marca, d, dominio)
    if e:
        out = _com_entrada(ident, e, marca)
        # Com o site da campanha escolhido (serviços na .com, produtos na .pt), a ligação é a desse site e não a
        # da ficha da Marca.
        pelo_site = bool(dominio) and e.get("dominio") == dominio
        if pelo_site:
            out["contactos"]["site"] = "https://" + dominio
        elif not (e.get("contactos") or {}).get("site") and e.get("dominio"):
            out["contactos"].setdefault("site", "https://" + e["dominio"])
        for chave, campo in (("site", "orbit_site"), ("email", "orbit_email"), ("telefone", "orbit_telefones")):
            if b.get(campo) and not (pelo_site and chave == "site"):
                out["contactos"][chave] = b.get(campo)
        return out
    # Outra marca: nunca com o logótipo das Definições (era o da marca principal). Sem logótipo na ficha, o modelo
    # escreve o nome; a cor só muda se a marca tiver uma.
    out = {**ident, "nome": marca, "logotipos": {"claro": _absoluto(b.image)} if b.get("image") else {},
           "cores": dict(ident.get("cores") or {}), "contactos": dict(ident.get("contactos") or {})}
    if b.get("orbit_cor"):
        out["cores"]["primaria"] = b.orbit_cor
    for chave, campo in (("site", "orbit_site"), ("email", "orbit_email"), ("telefone", "orbit_telefones")):
        if b.get(campo):
            out["contactos"][chave] = b.get(campo)
    return out


def _absoluto(u: str | None) -> str | None:
    """Os anexos do Frappe guardam caminhos («/files/x.png»). Um email abre-se
    fora do site: tem de levar o endereço completo."""
    if not u:
        return None
    return u if u.startswith(("http://", "https://")) else _url(u)


CAMPOS_DO_BLOCO = ("tipo", "rotulo", "titulo", "subtitulo", "texto", "botao_texto", "url", "alinhar", "fundo",
                   "cor_botao", "colunas", "maximo", "posicao", "margens",
                   # F1b (03-12-2026): produtos lidos na loja da marca (orbit/marketing/loja_produtos.py)
                   "produtos_fonte", "loja", "produtos_categoria", "produtos_ids", "produtos_fixados",
                   # F2 (04-12-2026): estilo por bloco e os blocos novos (docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md §13)
                   "variante", "espaco_cima", "espaco_baixo", "esconder_em", "titulo_2", "texto_2", "botao_texto_2",
                   "url_2", "ligacoes",
                   # F4 (04-12-2026): texto alternativo das imagens e o bloco «Código HTML» (só a equipa o escreve)
                   "alt", "codigo",
                   # 14-12-2026: estilo de cada botão (painel «Botão» do editor, modelos._estilo_botao)
                   "bt_desenho", "bt_cor", "bt_cor_livre", "bt_cor_texto", "bt_tamanho", "bt_cantos", "bt_largura",
                   "bt2_desenho", "bt2_cor", "bt2_cor_livre", "bt2_cor_texto",
                   # F5 (04-12-2026): conteúdo por público (decidido por pessoa ao sair, envio.preparar)
                   "mostrar_a", "mostrar_modo",
                   # 04-12-2026: cor de fundo livre por bloco
                   "cor_fundo")


def conteudo(c, dados: dict | None = None) -> dict:
    """Os campos de uma campanha ou automação na forma que os modelos usam.
    `dados` é o que é só de um destinatário (os produtos que ELE comprou, a
    encomenda DELE) — por cima do conteúdo comum. Lê-se com `.get` porque a
    automação não tem todos os campos da campanha."""
    g = c.get
    k = {
        "modelo": modelos.POR_NOME.get(g("modelo"), "relacao"),
        "rotulo": g("rotulo"), "titulo": g("titulo_email"), "subtitulo": g("subtitulo"),
        "paragrafos": [p.strip() for p in (g("texto") or "").split("\n\n") if p.strip()],
        "cta_texto": g("cta_texto"), "cta_url": g("cta_url"),
        "imagem_topo": _absoluto(g("imagem_topo")),
        "destaque": {"texto": g("destaque_texto"), "subtexto": g("destaque_subtexto")} if g("destaque_texto") else {},
        "evento": {"data": g("evento_data"), "hora": g("evento_hora"), "local": g("evento_local")},
        "assinatura": g("assinatura"),
        "itens": [{"titulo": i.titulo, "texto": i.texto, "url": i.url, "imagem": _absoluto(i.imagem)}
                  for i in (g("itens") or [])],
        "produtos": [{"nome": p.nome, "preco": p.preco, "preco_antigo": p.get("preco_antigo"),
                      "etiqueta": p.get("etiqueta"), "url": p.url, "imagem": _absoluto(p.imagem),
                      "descricao": p.descricao} for p in (g("produtos") or [])],
        "blocos": [{**{k: b.get(k) for k in CAMPOS_DO_BLOCO}, "imagem": _absoluto(b.get("imagem")),
                    "imagem_2": _absoluto(b.get("imagem_2")), "imagem_3": _absoluto(b.get("imagem_3")),
                    "_nome": b.get("name")}
                   for b in (g("blocos") or []) if b.get("tipo")],
    }
    from orbit.marketing import loja_produtos
    for b in k["blocos"]:
        ps = loja_produtos.do_bloco(b, g("marca"), g("estado"))
        if ps is not None:
            b["_produtos"] = ps
        b.pop("produtos_fixados", None)
    if dados:
        if dados.get("produtos") is not None:
            k["produtos"] = dados["produtos"]
        if dados.get("cta_url"):
            k["cta_url"] = dados["cta_url"]
        # F5 do editor: os blocos que esta pessoa não vê (por segmento) e os produtos escolhidos para ela
        fora = set(dados.get("ocultos") or [])
        if fora:
            k["blocos"] = [b for b in k["blocos"] if b.get("_nome") not in fora]
        for b in k["blocos"]:
            ps = (dados.get("produtos_bloco") or {}).get(b.get("_nome") or "")
            if ps is not None:
                b["_produtos"] = ps
    return k


_CAMPO_PESSOAL = re.compile(r"\{\{\s*nome\s*(?:\|\s*([^}]*?)\s*)?\}\}")


def _pessoal(texto: str | None, r: dict) -> str:
    """{{nome}} → o nome da pessoa. F3 (04-12-2026): {{nome|Cliente}} → «Cliente» quando não há nome (sem valor por
    omissão e sem nome, fica vazio, como sempre)."""
    nome = (r.get("nome") or "").strip()
    return _CAMPO_PESSOAL.sub(lambda m: nome or (m.group(1) or ""), texto or "")


def _url(caminho: str) -> str:
    """Endereço público do tenant, sempre em https (04-12-2026): sem `host_name` no site, o trabalho de envio
    (sem pedido) fazia http:// — e o List-Unsubscribe de um clique só vale em https (RFC 8058, Gmail)."""
    u = get_url(caminho)
    return "https://" + u[len("http://"):] if u.startswith("http://") else u


def url_publico(metodo: str, **params) -> str:
    from urllib.parse import urlencode
    return _url(f"/api/method/orbit.marketing.publico.{metodo}?{urlencode(params)}")


def compor(c, r: dict, token: str | None = None, dados: dict | None = None, edicao: bool = False) -> dict:
    """Sem `token` é pré-visualização ou teste: as ligações vão directas e não
    há píxel."""
    d = definicoes()
    k = conteudo(c, dados)
    # F3: na tela do editor os campos ficam como se escrevem ({{nome}}), para se poderem editar no sítio
    for campo in (() if edicao else ("rotulo", "titulo", "subtitulo", "assinatura")):
        if k.get(campo):
            k[campo] = _pessoal(k[campo], r)
    if not edicao:
        k["paragrafos"] = [_pessoal(p, r) for p in k["paragrafos"]]
    for b in ([] if edicao else k["blocos"]):
        for campo in ("titulo", "subtitulo", "texto", "titulo_2", "texto_2"):
            if b.get(campo):
                b[campo] = _pessoal(b[campo], r)
    ligacoes = modelos.ligacoes(k)

    def ir(u):
        if not token or not u or u not in ligacoes:
            return u or "#"
        return url_publico("ir", t=token, i=ligacoes.index(u))

    remover = _url(f"/deixar-de-receber?t={token}") if token else _url("/deixar-de-receber")
    html = modelos.gerar(
        k, identidade(d, c.get("marca"), c.get("dominio")), ir=ir, remover=remover,
        motivo=MOTIVO.get(r.get("mkt_base_legal") or "", ""),
        legal_texto=d.legal_texto or "",
        pixel=url_publico("aberto", t=token) if token and cint(d.medir_aberturas) else None,
        assunto=c.linha_assunto or "", pre_cabecalho=c.pre_cabecalho or "", img=imagens.recortar, edicao=edicao)
    return {"assunto": _pessoal(c.linha_assunto, r), "html": html,
            "sair_um_clique": url_publico("sair", t=token) if token else None}


def acrescentar_cabecalhos(queue_name: str, sair_um_clique: str) -> None:
    q = frappe.get_doc("Email Queue", queue_name)
    mensagem = q.message or ""
    if "List-Unsubscribe:" in mensagem:
        return
    quebra = "\r\n" if "\r\n" in mensagem.split("\n\n", 1)[0] + "\n" else "\n"
    novos = (f"List-Unsubscribe: <{sair_um_clique}>{quebra}"
             f"List-Unsubscribe-Post: List-Unsubscribe=One-Click{quebra}"
             f"Precedence: bulk{quebra}")
    q.db_set("message", novos + mensagem, update_modified=False)


@frappe.whitelist()
def previsualizar_rascunho(doc, edicao=0) -> dict:
    """A pré-visualização do que está no formulário, gravado ou não — é o que
    deixa ver a campanha a montar-se enquanto se escreve. Com `edicao`, cada
    bloco leva a marca que o editor de arrastar usa para o encontrar na tela
    (orbit/marketing/editor.py); o email que sai nunca a leva."""
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    dados = json.loads(doc) if isinstance(doc, str) else dict(doc)
    dados["doctype"] = "Campanha de Marketing"
    c = frappe.get_doc(dados)
    r = compor(c, {"nome": "Maria", "mkt_base_legal": "consentimento"}, edicao=bool(cint(edicao)))
    return {"assunto": r["assunto"], "html": r["html"]}
