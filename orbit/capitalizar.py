"""Nomes, empresas e moradas com maiúscula só no início de cada palavra (16-12-2026, regra do Vítor;
docs/PLANO-DADOS-CLIENTE-UNIFICADOS.md, memoria/regra_maiusculas_nomes_moradas.md).

O portal já escreve assim no CRM (app/capitalizar.py, a mesma regra). Aqui fica o que é escrito directamente no
Orbit — à mão, por importação, pelo VIES, pelo Desk ou pelos emails — antes de gravar, em todos os inquilinos.
Emails, NIF, códigos postais e telefones nunca se tocam: só os campos de ALVOS.
"""
from __future__ import annotations

import re

import frappe

# Cada palavra: maiúscula no início (também depois de hífen, barra, ponto, «&», parêntese), o resto em
# minúscula — só nas palavras escritas TODAS em maiúsculas ou todas em minúsculas.
# Cada palavra: maiúscula no início (também depois de hífen, barra, ponto, «&», parêntese), o resto em
# minúscula — só nas palavras escritas TODAS em maiúsculas ou todas em minúsculas.
# Cada palavra: maiúscula no início (também depois de hífen, barra, ponto, «&», parêntese), o resto em
# minúscula — só nas palavras escritas TODAS em maiúsculas ou todas em minúsculas.
# Cada palavra: maiúscula no início (também depois de hífen, barra, ponto, «&», parêntese), o resto em
# minúscula — só nas palavras escritas TODAS em maiúsculas ou todas em minúsculas.
_INICIO = re.compile(r"(^|[\-‐–—/.(\"«&])(\w)", re.UNICODE)
# Apóstrofo: só depois de uma letra sozinha no início («D'Emoções», «O'Neill»); «Capelo's», «Sushi'n» ficam.
_APOSTROFO = re.compile(r"(^|[^\w])(\w)(['’])(\w)(?=\w)", re.UNICODE)
_DOMINIO = re.compile(r"://|^www\.|^[\w.-]+\.[a-z]{2,}/?$|@", re.I)
# Partículas em minúscula, excepto como primeira palavra (16-12-2026, Vítor): «Rua do Alecrim»,
# «Tecnologia e Serviços», «Azeitona com Alecrim». Português, espanhol (FORTAVIA) e as do inglês.
PARTICULAS = {"de", "da", "do", "das", "dos", "em", "na", "no", "nas", "nos", "à", "às", "ao", "aos", "del"}
# Artigos, «e», «com», «para» e as do inglês: em minúscula, mas num nome já escrito à mão com maiúscula
# ficam como estão — fazem parte do nome («Restaurante A Gralha», «Ruela O Rei dos Mares», «Condenso & La
# Rosa», «F A Cordeiro», «S. A», «Buzz Com», «All To Go», «Son Of a Burguer»).
ARTIGOS = {"a", "o", "as", "os", "e", "y", "la", "las", "los", "com", "para", "por", "pela", "pelo", "pelas",
           "pelos", "sem", "for", "the", "of", "and", "to", "with"}
_ABREV_NUMERO = re.compile(r"^n\.?[º°]", re.I)   # «nº 9», «n.º 22» ficam como estão
# Num nome todo em maiúsculas (VIES), palavras de até 3 letras são siglas («BGW S.A», «ICA», «SDM»),
# excepto estas palavras comuns:
_CURTAS_COMUNS = {"lda", "rua", "são", "sao", "bar", "pão", "pao", "mar", "sol", "luz", "paz", "chá", "cha",
                  "sul", "lar", "via", "rei", "sá", "sa.", "ind", "av", "av.", "dr", "dr.", "dra", "eng"}
_EMPRESA = re.compile(r"(?i)\b(lda|ltd|unip|unipessoal|s\.?\s?a|sarl|gmbh|s\.?l)\b\.?|[—(]")
_VOGAIS = set("aeiouáàâãéêíóôõúy")


def _maiuscula(p: str) -> str:
    p = _INICIO.sub(lambda m: m.group(1) + m.group(2).upper(), p.lower())
    return _APOSTROFO.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + m.group(4).upper(), p)


def _palavra(p: str, primeira: bool, tudo_maiusculas: bool, pessoa: bool = False) -> str:
    if not p:
        return p
    letras = [c for c in p if c.isalpha() and c not in "ºª"]
    baixo = p.lower()
    if p[0].isdigit() or _DOMINIO.search(p) or _ABREV_NUMERO.match(p):   # «1ºE», «2D», «site.pt», «nº»
        return p
    if "/" in p and len(letras) <= 6 and not tudo_maiusculas:
        return p                                       # «R/c», «rc/esq»: abreviaturas de andar como escritas
    pre = p[:len(p) - len(p.lstrip("(«\"'"))]          # «(do Mercado)»: a palavra conta sem o parêntese
    if pre and p[len(pre):]:
        return pre + _palavra(p[len(pre):], True, tudo_maiusculas, pessoa)   # dentro do parêntese é 1.ª palavra
    if baixo in PARTICULAS or baixo in ARTIGOS:
        if primeira:
            # «de Oliveira Soares» (apelido) fica em minúscula; «DE …» do VIES ou «de» isolado passa a maiúscula
            return p if (not tudo_maiusculas and p.islower() and len(p) > 1) else _maiuscula(p)
        if baixo in ARTIGOS and not tudo_maiusculas and p[:1].isupper():
            return p
        return baixo
    if any(c.isupper() for c in letras[1:]) and any(c.islower() for c in letras):
        return p                                       # escrita assim de propósito: «MBontime», «GmbH», «JFusados»
    if len(letras) <= 2 and letras and all(c.isupper() for c in letras):
        return p                                       # siglas curtas e iniciais: «WP», «SA», «TT», «F»
    if letras and all(c.isupper() for c in letras):
        if pessoa:   # nome de pessoa: «da SILVA», «MARIA JOSÉ» → «Silva», «Maria José»; «SGHK» e, num nome
            if not (set(baixo) & _VOGAIS):            # misto, siglas até 4 letras («TIC Silva») ficam
                return p
            return p if (not tudo_maiusculas and len(letras) <= 4) else _maiuscula(p)
        if not tudo_maiusculas:
            return p                                   # sigla num nome normal: «Grupo SDM», «Rank Math SEO»
        if not (set(baixo) & _VOGAIS):
            return p                                   # sem vogais é sigla: «BGW», «LFPZ»
        if len(letras) <= 3 and baixo.strip(".,") not in _CURTAS_COMUNS:
            return p                                   # «ICA», «MBA»
    return _maiuscula(p)


def capitalizar(v, pessoa: bool = False):
    """`pessoa`: campos de nome de pessoa — palavras em maiúsculas com mais de 3 letras não são siglas."""
    if not isinstance(v, str) or not v.strip():
        return v
    v = " ".join(v.split())
    if pessoa and _EMPRESA.search(v):
        pessoa = False                                 # empresa guardada num campo de pessoa («— MOMI Lda»)
    letras = [c for c in v if c.isalpha() and c not in "ºª"]   # «º»/«ª» não contam
    tudo = bool(letras) and all(c.isupper() for c in letras)   # como vem do VIES
    if tudo and " " not in v and len(letras) <= (3 if pessoa else 5):
        return v                                       # uma só palavra curta em maiúsculas é sigla: «REPA», «UDEX»
    out, primeira = [], True
    for p in v.split(" "):
        out.append(_palavra(p, primeira, tudo, pessoa))
        primeira = not any(c.isalnum() for c in p)     # depois de «—», «-», «(» volta a ser primeira
    return " ".join(out)

ALVOS = {
    "CRM Organization": ("organization_name", "morada_notificacoes"),
    "Address": ("address_title", "address_line1", "address_line2", "city", "county", "state"),
    "Contact": ("first_name", "middle_name", "last_name", "company_name"),
    "CRM Lead": ("first_name", "middle_name", "last_name", "lead_name", "organization"),
    "Customer": ("customer_name",),
}
_TIPOS_TEXTO = ("Data", "Small Text", "Text")
# Nomes de pessoa: palavras em maiúsculas com mais de 3 letras não são siglas («da SILVA» → «da Silva»)
_PESSOA = {"first_name", "middle_name", "last_name", "lead_name"}


def antes_de_validar(doc, method=None):
    """before_validate: o Contact e a Lead recompõem o nome completo a seguir, já com os nomes acertados."""
    try:
        meta = frappe.get_meta(doc.doctype)
        for campo in ALVOS.get(doc.doctype, ()):
            f = meta.get_field(campo)
            if not f or f.fieldtype not in _TIPOS_TEXTO:
                continue
            v = doc.get(campo)
            novo = capitalizar(v, pessoa=campo in _PESSOA)
            if novo != v:
                doc.set(campo, novo)
    except Exception:  # noqa: BLE001 — nunca impedir a gravação
        frappe.log_error(title=f"Orbit: capitalizar {doc.doctype} {doc.name}")
