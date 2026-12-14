"""Verificação de uma campanha antes de ir a aprovar (F5 do editor, 04-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).

Nunca trava: diz o que pode correr mal — ligações que não abrem, imagens sem texto alternativo, botões com pouco
contraste, email pesado demais para o Gmail, assunto longo ou com palavras que os filtros de spam castigam. O editor
mostra-a no botão «Verificar»; ao pedir a aprovação fica como comentário na campanha, para quem aprova ver.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor

import frappe

from orbit.marketing import mensagem, modelos

_SPAM = ("grátis", "gratuito", "100%", "ganhe dinheiro", "dinheiro fácil", "clique aqui", "urgente", "última oportunidade",
         "oferta imperdível", "sem custos", "risco zero", "garantido", "compre já", "parabéns, ganhou", "prémio")
_CAMPOS_IMAGEM = ("imagem", "imagem_2", "imagem_3")
_COM_BOTAO = ("Botão", "Dois botões", "Faixa de chamada", "Imagem e texto", "Título")


def _abre(url: str) -> tuple[str, str | None]:
    import requests
    cab = {"User-Agent": "Mozilla/5.0 (compatible; StratechnaOrbit/1.0; verificacao-de-ligacoes)"}
    try:
        r = requests.head(url, timeout=8, allow_redirects=True, headers=cab)
        if r.status_code in (403, 405, 501) or r.status_code >= 500:
            r = requests.get(url, timeout=10, allow_redirects=True, headers=cab, stream=True)
            r.close()
        return url, None if r.status_code < 400 else f"responde {r.status_code}"
    except Exception as e:   # noqa: BLE001 — qualquer falha de rede é «não abre»
        return url, "não abre (" + type(e).__name__ + ")"


def texto_visivel(html: str) -> str:
    """O texto que a pessoa lê: sem cabeça, estilos, scripts, comentários nem etiquetas."""
    from html import unescape
    t = re.sub(r"<!--.*?-->|<head\b.*?</head>|<style\b.*?</style>|<script\b.*?</script>", " ", html or "", flags=re.S | re.I)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", t)))


def palavras_spam(assunto: str, pre_cabecalho: str, html: str) -> dict:
    """{palavra: [onde]} com onde em «no assunto», «no pré-cabeçalho», «no email» (o texto visível)."""
    assunto, pre, corpo = (assunto or "").lower(), (pre_cabecalho or "").lower(), texto_visivel(html).lower()
    out = {}
    for p in _SPAM:
        onde = (["no assunto"] if p in assunto else []) + (["no pré-cabeçalho"] if p in pre else []) \
            + (["no email"] if corpo.count(p) > pre.count(p) else [])   # o pré-cabeçalho vai escondido no corpo
        if onde:
            out[p] = onde
    return out


def avaliar(c, html: str | None = None, ligacoes: bool = True) -> list:
    """Lista de {nivel: «erro»|«aviso», texto} — vazia quando está tudo bem."""
    k = mensagem.conteudo(c)
    out = []
    blocos = k.get("blocos") or []
    # 1. ligações
    if ligacoes:
        urls = [u for u in dict.fromkeys(modelos.ligacoes(k)) if u and re.match(r"^https?://", u)][:40]
        with ThreadPoolExecutor(max_workers=8) as ex:
            for u, erro in ex.map(_abre, urls):
                if erro:
                    out.append({"nivel": "erro", "texto": f"A ligação {u} {erro}."})
    for i, b in enumerate(blocos):
        n = f"Bloco {i + 1} («{b.get('tipo')}»)"
        # 2. texto alternativo
        if any(b.get(f) for f in _CAMPOS_IMAGEM) and not (b.get("alt") or "").strip() and b.get("tipo") != "Vídeo":
            out.append({"nivel": "aviso", "texto": f"{n}: a imagem não tem texto alternativo — quem tem as imagens "
                                                   "desligadas (muitos no Outlook) e os leitores de ecrã não sabem o que mostra."})
        # 3. contraste do botão
        cor = (b.get("cor_botao") or "").strip()
        if b.get("tipo") in _COM_BOTAO and re.match(r"^#[0-9a-fA-F]{6}$", cor):
            if modelos._contraste(cor, modelos._sobre(cor)) < 4.5:
                out.append({"nivel": "aviso", "texto": f"{n}: a cor do botão ({cor}) tem pouco contraste com o texto "
                                                       "— escolha uma cor mais escura ou mais clara."})
        # 14-12-2026: as cores escolhidas no painel de cada botão (cor e cor do texto)
        for campo, qual in (("botao_texto", "do botão"), ("botao_texto_2", "do 2.º botão")):
            e = modelos._estilos(b).get(campo) or {}
            fundo, letra = str(e.get("cor") or ""), str(e.get("cor_texto") or "")
            if not (re.match(r"^#[0-9a-fA-F]{6}$", fundo) or re.match(r"^#[0-9a-fA-F]{6}$", letra)):
                continue
            if not re.match(r"^#[0-9a-fA-F]{6}$", fundo):
                fundo = "#22303d"
            letra = letra if re.match(r"^#[0-9a-fA-F]{6}$", letra) else modelos._sobre(fundo)
            if modelos._contraste(fundo, letra) < 4.5:
                out.append({"nivel": "aviso", "texto": f"{n}: o texto {qual} ({letra}) lê-se mal sobre a cor {fundo} — "
                                                       "escolha cores com mais contraste."})
        if b.get("tipo") in ("Botão", "Dois botões") and b.get("botao_texto") and not (b.get("url") or "").strip():
            out.append({"nivel": "erro", "texto": f"{n}: o botão não tem endereço — não aparece no email."})
    # 4. tamanho
    if html is None:
        html = mensagem.compor(c, {"nome": "Maria", "mkt_base_legal": "consentimento"})["html"]
    kb = round(len(html.encode()) / 1024, 1)
    if kb > 100:
        out.append({"nivel": "erro", "texto": f"O email tem {kb} KB: o Gmail corta-o a partir de 102 KB e esconde o fim, "
                                              "incluindo a ligação para deixar de receber."})
    elif kb > 80:
        out.append({"nivel": "aviso", "texto": f"O email tem {kb} KB, perto do limite de 102 KB do Gmail."})
    # 5. assunto e palavras de spam
    assunto = (c.get("linha_assunto") or "").strip()
    if len(assunto) > 60:
        out.append({"nivel": "aviso", "texto": f"O assunto tem {len(assunto)} caracteres: no telemóvel aparecem ≈ 40."})
    if assunto and sum(1 for ch in assunto if ch.isupper()) > max(8, len(assunto) * 0.5):
        out.append({"nivel": "aviso", "texto": "O assunto está quase todo em maiúsculas — os filtros de spam castigam."})
    if "!!" in assunto or assunto.count("!") > 1:
        out.append({"nivel": "aviso", "texto": "O assunto tem vários pontos de exclamação — os filtros de spam castigam."})
    # Só o que se lê (04-12-2026): antes procurava no HTML inteiro e o «100%» do CSS (`text-size-adjust: 100%`,
    # larguras) dava sempre aviso. O editor sublinha no email as palavras de `palavras`.
    achadas = palavras_spam(assunto, c.get("pre_cabecalho") or "", html)
    if achadas:
        out.append({"nivel": "aviso", "texto": "Palavras que alguns filtros de spam castigam: " + ", ".join(
            f"«{p}»" + (f" ({onde})" if (onde := ", ".join(x for x in w if x != "no email")) else "")
            for p, w in achadas.items())
            + (". As do texto estão sublinhadas no email." if any("no email" in w for w in achadas.values()) else ".")
            + " Não é proibido, mas use-as com moderação, sobretudo no assunto.",
            "palavras": [p for p, w in achadas.items() if "no email" in w]})
    # 6. o texto de partida dos modelos tem [ ] para completar (04-12-2026)
    visivel = re.sub(r"<!--.*?-->|<style.*?</style>|<[^>]+>", " ", html, flags=re.S)
    falta = list(dict.fromkeys(re.findall(r"\[[^\[\]<>{}]{1,60}\]", " ".join(
        [assunto, c.get("pre_cabecalho") or "", visivel]))))
    if falta:
        out.append({"nivel": "erro", "texto": "Falta completar o texto do modelo: " + ", ".join(f"«{x}»" for x in falta[:8])
                    + (" e outros." if len(falta) > 8 else ".")})
    if not (c.get("pre_cabecalho") or "").strip():
        out.append({"nivel": "aviso", "texto": "Falta o pré-cabeçalho (o texto que aparece ao lado do assunto na caixa de entrada)."})
    return out


@frappe.whitelist(methods=["POST"])
def verificar(doc) -> list:
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    dados = json.loads(doc) if isinstance(doc, str) else dict(doc)
    dados["doctype"] = "Campanha de Marketing"
    return avaliar(frappe.get_doc(dados))


def comentar(c):
    """Ao pedir a aprovação: o resultado fica na campanha como comentário (sem travar)."""
    try:
        r = avaliar(c)
    except Exception:   # noqa: BLE001 — a verificação nunca impede o pedido de aprovação
        frappe.log_error(title="orbit.marketing.verificar")
        return
    if r:
        c.add_comment("Comment", "Verificação antes da aprovação:<br>" + "<br>".join(
            ("✕ " if x["nivel"] == "erro" else "• ") + frappe.utils.escape_html(x["texto"]) for x in r))
