"""O editor de newsletters de arrastar e largar no /orbit (F1, 03-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).

Arrastar sim, paginação livre não (D0): o editor mexe só na lista de blocos da campanha («Bloco de Campanha») —
ordem, acrescentar, duplicar, apagar, campos de cada bloco. O desenho é sempre o dos modelos (`modelos.py`, MJML),
com a identidade da marca; a tela do editor é o próprio email, desenhado aqui em modo de edição.

Ligado por tenant: `orbit_editor_email: 1` no site_config (D10: a Stratechna primeiro). Sem o interruptor, a ficha
da campanha mostra a tabela de blocos de sempre.
"""

import json
import re

import frappe
from frappe.utils import cint

from orbit.marketing import mensagem

# O que um bloco novo traz já escrito (o texto de exemplo é para trocar; nada aqui finge ser real).
POR_OMISSAO = {
    "Título": {"rotulo": "Novidade", "titulo": "Um título que chama a atenção", "subtitulo": "E uma frase por baixo"},
    "Texto": {"texto": "{{nome}}, escreva aqui o texto da mensagem.\n\nUm segundo parágrafo curto."},
    "Botão": {"botao_texto": "Saber mais", "alinhar": "Centro", "variante": "Cheio"},
    "Dois botões": {"botao_texto": "Comprar", "botao_texto_2": "Saber mais", "alinhar": "Centro",
                    "variante": "Cheio e contorno"},
    "Duas colunas": {"variante": "Texto e texto", "titulo": "Primeiro ponto", "texto": "Uma frase curta que explica.",
                     "titulo_2": "Segundo ponto", "texto_2": "Outra frase curta."},
    "Vídeo": {"titulo": "Veja o vídeo"},
    "Redes sociais": {"variante": "Ícones", "alinhar": "Centro"},
    "Cabeçalho": {"variante": "Logótipo e site"},
    "Rodapé": {"variante": "Completo"},
    "Imagem": {"margens": "Com margens"},
    "Imagem com título": {"rotulo": "Destaque", "titulo": "Fotografia com título", "botao_texto": "Ver mais"},
    "Imagem e texto": {"titulo": "Imagem e texto lado a lado", "texto": "Uma frase que explica.", "botao_texto": "Saber mais"},
    "Faixa de destaque": {"titulo": "−15%", "subtitulo": "Só até domingo"},
    "Faixa de chamada": {"titulo": "Precisa de ajuda?", "texto": "Fale connosco.", "botao_texto": "Falar connosco"},
    "Produtos": {"produtos_fonte": "Novidades", "maximo": 3},
    "Produto em destaque": {"produtos_fonte": "Novidades", "botao_texto": "Ver produto"},
    "Testemunho": {"texto": "Só testemunhos reais, com autorização de quem os deu.", "titulo": "Nome", "subtitulo": "Empresa"},
    "Cupão": {"titulo": "CÓDIGO", "texto": "O que o código dá", "subtitulo": "Válido até…"},
    "Assinatura": {"texto": "Com os melhores cumprimentos,\nA equipa"},
}

# Secções prontas (§4.3 do plano; F2, 04-12-2026): sequências de blocos que se largam de uma vez e ficam desfeitas em
# blocos editáveis. Cada bloco é o nome do tipo ou {"tipo": …, campos que mudam o que vem por omissão}.
SECCOES = [
    {"nome": "Abertura", "sub": "Sobretítulo, título, texto e botão", "blocos": ["Título", "Texto", "Botão"]},
    {"nome": "Destaque com imagem", "sub": "Fotografia com título e botão", "blocos": ["Imagem com título"]},
    {"nome": "Imagem e texto", "sub": "Lado a lado", "blocos": ["Imagem e texto"]},
    {"nome": "Duas colunas com imagens", "sub": "Imagem, título e ligação em cada coluna",
     "blocos": [{"tipo": "Duas colunas", "variante": "Imagem e texto em cada coluna",
                 "botao_texto": "Saber mais", "botao_texto_2": "Saber mais"}]},
    {"nome": "Novidades da loja", "sub": "Título e produtos novos", "blocos": ["Título", "Produtos", "Botão"],
     "loja": True},
    {"nome": "Produto do mês", "sub": "Um produto em destaque e três relacionados",
     "blocos": ["Produto em destaque", "Texto", {"tipo": "Produtos", "maximo": 3}], "loja": True},
    {"nome": "Promoção", "sub": "Faixa −% e produtos em promoção",
     "blocos": ["Faixa de destaque", "Produtos", {"tipo": "Botão", "cor_botao": "Destaque"}],
     "loja": True, "fonte": "Em promoção"},
    {"nome": "Mais vendidos", "sub": "Os que mais saem na loja", "blocos": ["Título", "Produtos"], "loja": True,
     "fonte": "Mais vendidos"},
    {"nome": "Comprar ou saber mais", "sub": "Texto e dois botões", "blocos": ["Texto", "Dois botões"]},
    {"nome": "Prova", "sub": "Números e testemunho", "blocos": ["Números", "Testemunho"]},
    {"nome": "Vantagens", "sub": "Título e três vantagens em colunas",
     "blocos": ["Título", {"tipo": "Vantagens em colunas", "fundo": "Suave"}]},
    {"nome": "Evento", "sub": "Título, data/hora/local e inscrição",
     "blocos": [{"tipo": "Título", "alinhar": "Centro"}, "Evento", {"tipo": "Botão", "botao_texto": "Inscrever-me"}]},
    {"nome": "Vídeo", "sub": "Capa com ▶ que leva ao vídeo", "blocos": ["Vídeo"]},
    {"nome": "Cupão", "sub": "Código com validade", "blocos": ["Cupão"]},
    {"nome": "Chamada final", "sub": "Faixa com botão", "blocos": ["Faixa de chamada"]},
    {"nome": "Faixa da marca", "sub": "Título e botão sobre a cor da marca",
     "blocos": [{"tipo": "Título", "fundo": "Marca", "alinhar": "Centro"},
                {"tipo": "Botão", "fundo": "Marca", "alinhar": "Centro", "espaco_baixo": "Pequeno"}]},
    {"nome": "Despedida", "sub": "Separador, assinatura e redes", "blocos": ["Separador", "Assinatura", "Redes sociais"]},
]

GRUPOS = [
    ("Texto", ["Título", "Texto", "Botão", "Dois botões", "Duas colunas", "Assinatura"]),
    ("Loja", ["Produtos", "Produto em destaque", "Cupão", "Faixa de destaque"]),
    ("Imagem", ["Imagem", "Imagem com título", "Imagem e texto", "Galeria", "Vídeo"]),
    ("Prova e chamada", ["Números", "Vantagens em colunas", "Testemunho", "Faixa de chamada"]),
    ("Da campanha", ["Lista de artigos", "Evento"]),
    ("Arrumação", ["Separador", "Espaço", "Redes sociais", "Código HTML"]),
]


def ligado() -> bool:
    return bool(cint(frappe.conf.get("orbit_editor_email")))


def _tipos_do_campo(depends_on: str | None) -> list | None:
    """`eval:["Título", "Botão"].includes(doc.tipo)` → ["Título", "Botão"]; outra condição → None (o editor avalia)."""
    if not depends_on or ".includes(doc.tipo)" not in depends_on:
        return None
    if depends_on.split(".includes(doc.tipo)", 1)[1].strip():
        return None   # há mais condições (ex.: «&& doc.produtos_fonte …»): o editor avalia a expressão toda
    try:
        return json.loads(depends_on.split("eval:", 1)[1].split(".includes", 1)[0])
    except ValueError:
        return None


@frappe.whitelist()
def catalogo() -> dict:
    """Tudo o que o editor precisa de uma vez: blocos (com os campos de cada um), secções e lojas."""
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    meta = frappe.get_meta("Bloco de Campanha")
    campos, grupo = [], "Conteúdo"
    for f in meta.fields:
        if f.fieldname == "cb_aspecto":
            grupo = "Estilo"
        if f.fieldname == "produtos_fonte":
            grupo = "Produtos"
        if f.fieldtype in ("Column Break", "Section Break", "HTML") or f.hidden or f.fieldname == "tipo":
            continue
        campos.append({"grupo": grupo, "campo": f.fieldname, "rotulo": f.label, "tipo": f.fieldtype, "opcoes": (f.options or "").split("\n")
                       if f.fieldtype == "Select" else f.options, "tipos": _tipos_do_campo(f.depends_on),
                       "condicao": f.depends_on if not _tipos_do_campo(f.depends_on) else None,
                       "descricao": f.description})
    tipos = (meta.get_field("tipo").options or "").split("\n")
    from orbit.marketing import loja_produtos
    from orbit.marketing import modelos, preparacao
    return {"tipos": tipos, "grupos": GRUPOS, "campos": campos, "por_omissao": POR_OMISSAO, "seccoes": SECCOES,
            "equipa": preparacao.da_casa(), "variantes": modelos.VARIANTES, "so_fundos_claros": modelos.SO_FUNDOS_CLAROS, "fixos": modelos.FIXOS,
            "lojas": loja_produtos.lojas(), "maximo_produtos": loja_produtos.MAXIMO,
            "segmentos": frappe.get_all("Segmento de Marketing", pluck="name", order_by="name", limit=200)}


@frappe.whitelist()
def desenhar(doc) -> dict:
    """O email em modo de edição (cada bloco marcado com `ob ob-<n>`), o tamanho do que sai e os avisos."""
    r = mensagem.previsualizar_rascunho(doc, edicao=1)
    html = r["html"]
    # o tamanho do email que sai: o de edição só tem a mais as classes das marcas
    kb = round((len(html.encode()) - html.count('class="ob') * 14) / 1024, 1)
    avisos = []
    if kb > 80:
        avisos.append(f"O email tem ≈ {kb} KB. A partir de 102 KB o Gmail corta-o e esconde o fim (e a ligação de "
                      "remover). Tire blocos ou produtos.")
    dados = json.loads(doc) if isinstance(doc, str) else dict(doc)

    def na_tela(i):   # 14-12-2026: os blocos vazios têm um lugar na tela (ob-falta), mas não saem no email
        return (f'ob-{i}"' in html or f"ob-{i} " in html) and f"ob-{i} ob-falta" not in html
    for i, b in enumerate(dados.get("blocos") or []):
        if b.get("tipo") in ("Produtos", "Produto em destaque") and (b.get("produtos_fonte") or "Montra da campanha") != "Montra da campanha":
            if not na_tela(i):
                avisos.append(f"O bloco {i + 1} («{b['tipo']}») não encontrou produtos na loja com essa regra — não aparece no email.")
        elif b.get("tipo") in ("Produtos", "Produto em destaque") and not (dados.get("produtos") or []):
            avisos.append(f"O bloco {i + 1} («{b['tipo']}») segue a montra da campanha, que está vazia — escolha «Que produtos».")
        elif b.get("tipo") == "Redes sociais" and not na_tela(i):
            avisos.append(f"O bloco {i + 1} («Redes sociais») não tem redes para mostrar: a identidade da marca não "
                          "tem endereços das redes.")
        if b.get("esconder_em") == "No computador":
            avisos.append(f"O bloco {i + 1} está escondido no computador — no Outlook do Windows aparece na mesma.")
    # blocos que o desenhador deixou de fora (ex.: botão sem endereço): o editor lista-os para se poderem escolher
    escondidos = [i for i in range(len(dados.get("blocos") or [])) if not na_tela(i)]
    return {"assunto": r["assunto"], "html": html, "kb": kb, "avisos": avisos, "escondidos": escondidos,
            **remetente_visto(dados), **paleta(dados)}


def remetente_visto(dados: dict) -> dict:
    """14-12-2026: o «De» como o destinatário o vê (nome da marca e endereço de envio), para a pré-visualização
    na caixa de correio do editor. Nunca falha: sem remetente, o editor mostra só o nome da marca."""
    from email.utils import parseaddr
    try:
        from orbit.marketing import envio
        de, _r = envio.de_e_responder(dados)
        nome, email = parseaddr(de or "")
        return {"remetente_nome": nome or None, "remetente_email": email or None}
    except Exception:   # noqa: BLE001
        return {}


def paleta(dados: dict) -> dict:
    """14-12-2026: as cores e as letras da marca da campanha (identidade vinda do portal, Identidade(s) de Marca),
    para o painel de estilo de cada elemento do editor."""
    from orbit.marketing import modelos
    try:
        ident = mensagem.identidade(None, dados.get("marca"), dados.get("dominio"))
    except Exception:
        ident = {}
    nomes = {"primaria": "Primária", "secundaria": "Secundária", "acento": "Destaque", "texto": "Texto", "fundo": "Fundo"}
    cores, vistas = [], set()
    ordem = ["primaria", "secundaria", "acento", "texto", "fundo"]
    for k, v in sorted((ident.get("cores") or {}).items(), key=lambda kv: ordem.index(kv[0]) if kv[0] in ordem else 9):
        v = str(v or "").strip()
        if re.match(r"^#[0-9a-fA-F]{6}$", v) and v.lower() not in vistas:
            vistas.add(v.lower())
            cores.append({"nome": nomes.get(k, k.capitalize()), "cor": v.upper()})
    for v, nome in (("#FFFFFF", "Branco"), ("#16191D", "Quase preto")):
        if v.lower() not in vistas:
            cores.append({"nome": nome, "cor": v})
    fontes = ident.get("fontes") or {}
    return {"paleta": cores, "fontes": {"titulos": modelos.nome_da_fonte(fontes.get("titulos")) or None,
                                        "texto": modelos.nome_da_fonte(fontes.get("texto")) or None,
                                        "seguras": list(modelos.FONTES_SEGURAS)}}


@frappe.whitelist(methods=["POST"])
def montar(doc) -> list:
    """Os blocos de uma campanha que ainda segue o modelo (04-12-2026): ao entrar no editor a campanha é desfeita em
    blocos, para cada parte do email ter as suas propriedades. Não grava — fica na ficha até «Guardar»."""
    frappe.has_permission("Campanha de Marketing", "write", throw=True)
    from orbit.marketing import modelos
    dados = json.loads(doc) if isinstance(doc, str) else dict(doc)
    dados["doctype"] = "Campanha de Marketing"
    c = frappe.get_doc(dados)
    k = mensagem.conteudo(c)
    return modelos.blocos_do_modelo(k["modelo"], k)


# ── F4 (04-12-2026): secções e emails guardados por marca, e versões da campanha ─────────────────────────────────
def _blocos_limpos(blocos) -> list:
    from orbit.marketing.doctype.campanha_de_marketing.campanha_de_marketing import blocos_da_versao
    linhas = json.loads(blocos) if isinstance(blocos, str) else list(blocos or [])
    return blocos_da_versao([frappe._dict(b) for b in linhas if (b or {}).get("tipo")])


@frappe.whitelist()
def guardados(marca: str | None = None) -> list:
    """As secções e os emails guardados que servem esta marca (os da marca e os sem marca)."""
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    ou = [["marca", "=", marca], ["marca", "is", "not set"]] if marca else None
    nomes = frappe.get_all("Modelo de Email", or_filters=ou, fields=["name", "nome", "genero", "marca", "modified"],
                           order_by="modified desc", limit=200, ignore_permissions=True)
    out = []
    for n in nomes:
        d = frappe.get_doc("Modelo de Email", n.name)
        out.append({**n, "blocos": _blocos_limpos([r.as_dict() for r in d.blocos])})
    return out


@frappe.whitelist(methods=["POST"])
def guardar(nome: str, genero: str = "Secção", marca: str | None = None, blocos=None) -> dict:
    frappe.has_permission("Campanha de Marketing", "write", throw=True)
    linhas = _blocos_limpos(blocos)
    if not linhas:
        frappe.throw("Não há blocos para guardar.")
    if any(b.get("tipo") == "Código HTML" for b in linhas):
        from orbit.marketing import preparacao
        if not preparacao.da_casa():
            linhas = [b for b in linhas if b.get("tipo") != "Código HTML"]
    d = frappe.get_doc({"doctype": "Modelo de Email", "nome": (nome or "").strip()[:140] or "Sem nome",
                        "genero": genero if genero in ("Secção", "Email inteiro") else "Secção",
                        "marca": marca or None, "blocos": linhas})
    d.insert(ignore_permissions=True)
    return {"name": d.name, "nome": d.nome}


@frappe.whitelist(methods=["POST"])
def apagar_guardado(name: str):
    frappe.has_permission("Campanha de Marketing", "write", throw=True)
    frappe.delete_doc("Modelo de Email", name, ignore_permissions=True)


@frappe.whitelist()
def versoes(campanha: str) -> list:
    frappe.has_permission("Campanha de Marketing", "read", doc=campanha, throw=True)
    return frappe.get_all("Versao de Campanha", filters={"campanha": campanha}, fields=["name", "resumo", "creation", "owner"],
                          order_by="creation desc", limit=30, ignore_permissions=True)


@frappe.whitelist()
def versao(name: str) -> list:
    v = frappe.db.get_value("Versao de Campanha", name, ["campanha", "blocos"], as_dict=True)
    if not v:
        frappe.throw("Versão inexistente.")
    frappe.has_permission("Campanha de Marketing", "read", doc=v.campanha, throw=True)
    return json.loads(v.blocos or "[]")
