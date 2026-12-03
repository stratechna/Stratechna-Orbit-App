"""O editor de newsletters de arrastar e largar no /orbit (F1, 03-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).

Arrastar sim, paginação livre não (D0): o editor mexe só na lista de blocos da campanha («Bloco de Campanha») —
ordem, acrescentar, duplicar, apagar, campos de cada bloco. O desenho é sempre o dos modelos (`modelos.py`, MJML),
com a identidade da marca; a tela do editor é o próprio email, desenhado aqui em modo de edição.

Ligado por tenant: `orbit_editor_email: 1` no site_config (D10: a Stratechna primeiro). Sem o interruptor, a ficha
da campanha mostra a tabela de blocos de sempre.
"""

import json

import frappe
from frappe.utils import cint

from orbit.marketing import mensagem

# O que um bloco novo traz já escrito (o texto de exemplo é para trocar; nada aqui finge ser real).
POR_OMISSAO = {
    "Título": {"rotulo": "Novidade", "titulo": "Um título que chama a atenção", "subtitulo": "E uma frase por baixo"},
    "Texto": {"texto": "{{nome}}, escreva aqui o texto da mensagem.\n\nUm segundo parágrafo curto."},
    "Botão": {"botao_texto": "Saber mais", "alinhar": "Centro"},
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

# Secções prontas: sequências de blocos que se largam de uma vez (§4.3 do plano; a biblioteca completa é da F2).
SECCOES = [
    {"nome": "Abertura", "sub": "Título, texto e botão", "blocos": ["Título", "Texto", "Botão"]},
    {"nome": "Novidades da loja", "sub": "Título e produtos novos", "blocos": ["Título", "Produtos", "Botão"],
     "loja": True},
    {"nome": "Produto do mês", "sub": "Um produto em destaque e texto", "blocos": ["Produto em destaque", "Texto"],
     "loja": True},
    {"nome": "Promoção", "sub": "Faixa −% e produtos em promoção", "blocos": ["Faixa de destaque", "Produtos", "Botão"],
     "loja": True, "fonte": "Em promoção"},
    {"nome": "Mais vendidos", "sub": "Os que mais saem na loja", "blocos": ["Título", "Produtos"], "loja": True,
     "fonte": "Mais vendidos"},
    {"nome": "Destaque com imagem", "sub": "Fotografia com título e botão", "blocos": ["Imagem com título"]},
    {"nome": "Imagem e texto", "sub": "Lado a lado", "blocos": ["Imagem e texto"]},
    {"nome": "Prova", "sub": "Números e testemunho", "blocos": ["Números", "Testemunho"]},
    {"nome": "Cupão", "sub": "Código com validade", "blocos": ["Cupão"]},
    {"nome": "Chamada final", "sub": "Faixa com botão", "blocos": ["Faixa de chamada"]},
    {"nome": "Despedida", "sub": "Separador e assinatura", "blocos": ["Separador", "Assinatura"]},
]

GRUPOS = [
    ("Texto", ["Título", "Texto", "Botão", "Assinatura"]),
    ("Loja", ["Produtos", "Produto em destaque", "Cupão", "Faixa de destaque"]),
    ("Imagem", ["Imagem", "Imagem com título", "Imagem e texto", "Galeria"]),
    ("Prova e chamada", ["Números", "Vantagens em colunas", "Testemunho", "Faixa de chamada"]),
    ("Da campanha", ["Lista de artigos", "Evento"]),
    ("Arrumação", ["Separador", "Espaço"]),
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
    campos = []
    for f in meta.fields:
        if f.fieldtype in ("Column Break", "Section Break", "HTML") or f.hidden or f.fieldname == "tipo":
            continue
        campos.append({"campo": f.fieldname, "rotulo": f.label, "tipo": f.fieldtype, "opcoes": (f.options or "").split("\n")
                       if f.fieldtype == "Select" else f.options, "tipos": _tipos_do_campo(f.depends_on),
                       "condicao": f.depends_on if not _tipos_do_campo(f.depends_on) else None,
                       "descricao": f.description})
    tipos = (meta.get_field("tipo").options or "").split("\n")
    from orbit.marketing import loja_produtos
    return {"tipos": tipos, "grupos": GRUPOS, "campos": campos, "por_omissao": POR_OMISSAO, "seccoes": SECCOES,
            "lojas": loja_produtos.lojas(), "maximo_produtos": loja_produtos.MAXIMO}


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
    for i, b in enumerate(dados.get("blocos") or []):
        if b.get("tipo") in ("Produtos", "Produto em destaque") and (b.get("produtos_fonte") or "Montra da campanha") != "Montra da campanha":
            if f'ob-{i}"' not in html:
                avisos.append(f"O bloco {i + 1} («{b['tipo']}») não encontrou produtos na loja com essa regra — não aparece no email.")
        elif b.get("tipo") in ("Produtos", "Produto em destaque") and not (dados.get("produtos") or []):
            avisos.append(f"O bloco {i + 1} («{b['tipo']}») segue a montra da campanha, que está vazia — escolha «Que produtos».")
    # blocos que o desenhador deixou de fora (ex.: botão sem endereço): o editor lista-os para se poderem escolher
    escondidos = [i for i in range(len(dados.get("blocos") or [])) if f'ob-{i}"' not in html and f"ob-{i} " not in html]
    return {"assunto": r["assunto"], "html": html, "kb": kb, "avisos": avisos, "escondidos": escondidos}
