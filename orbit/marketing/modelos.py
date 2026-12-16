"""Os doze modelos de email, montados com blocos e gerados em MJML.

Porque modelos e blocos, e não um editor livre (decisões do utilizador de
02-10 e 03-10-2026): a IA sabe encher um modelo; num editor livre cada
campanha passava a ser trabalho de paginação, e a identidade do cliente
perdia-se ao terceiro email. A variedade vem das doze estruturas e dos blocos;
a coerência vem de serem todas desenhadas com as cores, o logótipo, as fontes
e os dados da MARCA (`marca_identidade`).

## O desenho (segunda versão, 03-10-2026)

A primeira versão era correcta mas pobre — o utilizador comparou-a, com razão,
aos emails das grandes marcas. Esta segue o que eles fazem:

* **Cabeçalho e rodapé da marca.** Quando a identidade tem o logótipo para
  fundo escuro, o cabeçalho é uma faixa escura com um filete na cor de acento
  por cima — é o desenho dos emails de sistema da Stratechna (filete vermelho,
  faixa escura, logótipo a cores), e qualquer marca com as duas versões do
  logótipo fica assim. Sem essa versão, o cabeçalho é branco.
* **Fotografia a toda a largura**, com o texto num cartão por baixo ou num
  painel translúcido por cima; **imagem e texto lado a lado**, alternando;
  **cartões de produto** com fundo próprio, etiqueta, preço antigo riscado e
  botão; **faixas de chamada**, **números**, **testemunho**, **galeria** e
  **cupão** — os blocos que se vêem numa página feita em Elementor.
* **Tipografia com escala**: sobretítulo pequeno em maiúsculas na cor de
  acento, títulos grandes e pesados, texto a 16 px com entrelinha larga.
* **Imagens recortadas**, nunca esticadas: quem chama o `gerar` passa `img`,
  que devolve o endereço de uma versão recortada à medida (o portal e o Orbit
  têm cada um o seu recortador). Sem `img`, as fotografias da Pexels são
  recortadas pela própria Pexels e as outras seguem como vêm.

Porque MJML: um email não é uma página. O Outlook desenha com o motor do Word,
o Gmail corta estilos, e o telemóvel precisa de colunas que empilham. O MJML
traduz uma estrutura simples para as tabelas aninhadas que funcionam em todos.
Corre em Python (`mjml-python`, sem Node no servidor).

O conteúdo de uma campanha é um dicionário com campos opcionais; cada modelo
usa os que lhe servem e ignora os outros:

    modelo, rotulo, imagem_topo, titulo, subtitulo, paragrafos[], cta_texto, cta_url,
    produtos[{nome, descricao, preco, preco_antigo, etiqueta, url, imagem}],
    destaque{texto, subtexto}, itens[{titulo, texto, url, imagem}],
    evento{data, hora, local}, assinatura, blocos[]

Tudo o que é texto é escapado aqui. Nada do conteúdo entra no HTML em bruto.

UM SÓ MOTOR, DUAS CÓPIAS IGUAIS: o original vive no Orbit
(`orbit/marketing/modelos.py`, Stratechna-Orbit-App) e o portal usa uma cópia
fiel em `app/mailing_modelos.py`, para a pré-visualização que o cliente aprova
ser a mensagem que sai. Muda-se no Orbit e copia-se para cá — nunca o inverso.
É código puro, sem Frappe: testa-se e lê-se sem um site à volta.
"""
import contextvars
import copy
import html
import json
import re
from typing import Callable, Optional

MODELOS = {
    "newsletter":     {"nome": "Newsletter", "para": "notícias e artigos do mês",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "itens", "cta"]},
    "novidades":      {"nome": "Novidades", "para": "produtos ou serviços que chegaram",
                       "usa": ["titulo", "subtitulo", "paragrafos", "produtos", "cta"]},
    "promocao":       {"nome": "Promoção", "para": "desconto ou campanha com prazo",
                       "usa": ["imagem_topo", "destaque", "titulo", "paragrafos", "produtos", "cta"]},
    "produto":        {"nome": "Produto em destaque", "para": "um produto principal e alguns relacionados",
                       "usa": ["produtos", "titulo", "paragrafos", "cta"]},
    "catalogo":       {"nome": "Catálogo", "para": "uma montra de até seis produtos",
                       "usa": ["titulo", "subtitulo", "produtos", "cta"]},
    "sazonal":        {"nome": "Campanha sazonal", "para": "verão, regresso às aulas, saldos…",
                       "usa": ["imagem_topo", "titulo", "subtitulo", "paragrafos", "produtos", "cta"]},
    "evento":         {"nome": "Convite ou evento", "para": "feira, apresentação, webinar",
                       "usa": ["imagem_topo", "titulo", "evento", "paragrafos", "cta"]},
    "institucional":  {"nome": "Comunicado", "para": "aviso, mudança, novidade da empresa",
                       "usa": ["titulo", "paragrafos", "assinatura"]},
    "servicos":       {"nome": "Serviços", "para": "três serviços ou vantagens",
                       "usa": ["imagem_topo", "titulo", "subtitulo", "itens", "cta"]},
    "artigos":        {"nome": "Artigos", "para": "resumo de publicações do blog",
                       "usa": ["titulo", "paragrafos", "itens"]},
    "boas_vindas":    {"nome": "Boas-vindas", "para": "quem acabou de chegar",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "itens", "cta"]},
    "relacao":        {"nome": "Relação com o cliente", "para": "pós-compra, lembretes, reactivação",
                       "usa": ["titulo", "paragrafos", "produtos", "cta"]},
    # 04-12-2026: datas do ano e estruturas das melhores newsletters (só a ordem das secções — o desenho é o nosso).
    # Trazem um texto de partida (INICIOS) que entra na campanha ao escolher o modelo; o que está entre [ ] completa-se.
    "boas_festas":    {"nome": "Boas Festas", "para": "votos de fim de ano, horário e prazos",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "produtos", "assinatura"]},
    "natal":          {"nome": "Natal", "para": "sugestões de oferta e prazos de entrega",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "produtos", "cta"]},
    "ano_novo":       {"nome": "Ano Novo", "para": "o ano em números e o que vem aí",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "itens", "cta", "assinatura"]},
    "pascoa":         {"nome": "Páscoa", "para": "votos, sugestões e horário da Páscoa",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "produtos", "assinatura"]},
    "black_friday":   {"nome": "Black Friday", "para": "desconto forte com prazo curto",
                       "usa": ["destaque", "imagem_topo", "titulo", "produtos", "itens", "cta"]},
    "lancamento":     {"nome": "Lançamento", "para": "um produto ou serviço novo",
                       "usa": ["imagem_topo", "titulo", "itens", "produtos", "cta"]},
    "o_que_ha_de_novo": {"nome": "O que há de novo", "para": "melhorias de um produto ou serviço",
                       "usa": ["imagem_topo", "titulo", "paragrafos", "cta"]},
    "caso":           {"nome": "Caso de cliente", "para": "um resultado contado por quem o viveu",
                       "usa": ["imagem_topo", "titulo", "itens", "cta"]},
    "dicas":          {"nome": "Dicas e guias", "para": "ensinar algo útil em poucos minutos",
                       "usa": ["titulo", "paragrafos", "destaque", "cta"]},
    "evento_resumo":  {"nome": "Depois do evento", "para": "agradecer e partilhar o que se passou",
                       "usa": ["titulo", "paragrafos", "itens", "evento", "cta"]},
    "reativacao":     {"nome": "Reativação", "para": "quem não compra nem abre há algum tempo",
                       "usa": ["titulo", "paragrafos", "itens", "produtos", "cta"]},
    "avaliacao":      {"nome": "Pedido de avaliação", "para": "pedir uma opinião depois da compra",
                       "usa": ["titulo", "paragrafos", "cta", "assinatura"]},
}

LARGURA = 640
LATERAL = 40          # margem lateral do conteúdo
FUNDO_PAGINA = "#eceef1"
CINZA_TEXTO = "#4a4f57"
_HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")
CINZA_SUAVE = "#8a9099"
LINHA = "#e6e8eb"
FUNDO_CARTAO = "#f5f6f8"


def _e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def _url(u) -> str:
    u = str(u or "").strip()
    return u if u.lower().startswith(("https://", "http://")) else ""


def _lum(cor: str) -> float:
    c = (cor or "#000000").lstrip("#")
    try:
        r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return 0.0
    f = lambda x: x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _sobre(cor: str) -> str:
    """Texto legível sobre esta cor: branco ou quase preto, o que der mais contraste."""
    l = _lum(cor)
    return "#ffffff" if (1.05 / (l + 0.05)) >= ((l + 0.05) / 0.0625) else "#1d1d1f"


def _contraste(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _misturar(cor: str, com: str, quanto: float) -> str:
    def rgb(x):
        x = (x or "#888888").lstrip("#")
        try:
            return [int(x[i:i + 2], 16) for i in (0, 2, 4)]
        except ValueError:
            return [136, 136, 136]
    a, b = rgb(cor), rgb(com)
    return "#" + "".join(f"{int(p + (q - p) * quanto):02x}" for p, q in zip(a, b))


def _clarear(cor: str, quanto: float = 0.9) -> str:
    return _misturar(cor, "#ffffff", quanto)


def _escurecer(cor: str, quanto: float = 0.3) -> str:
    return _misturar(cor, "#000000", quanto)


def _pexels(u: str, w: int, h: Optional[int]) -> str:
    """As fotografias da Pexels recortam-se no próprio endereço."""
    base = u.split("?")[0]
    return f"{base}?auto=compress&cs=tinysrgb&w={w}" + (f"&h={h}&fit=crop" if h else "")


class _Tema:
    def __init__(self, ident: dict, img: Optional[Callable] = None):
        cores = ident.get("cores") or {}
        self.primaria = cores.get("primaria") or "#22303d"
        self.acento = cores.get("acento") or cores.get("secundaria") or self.primaria
        self.texto = cores.get("texto") or CINZA_TEXTO
        # 14-12-2026: a «cor do texto» do portal pode ser a de texto sobre fundo escuro (Arnox: #fcf1d6); num email
        # de fundo branco não se lia — só se usa se tiver contraste com o branco
        if not _HEX6.match(self.texto) or _contraste(self.texto, "#ffffff") < 4.5:
            self.texto = CINZA_TEXTO
        # Os títulos na cor da marca só quando ela é escura o bastante para
        # ser lida como texto; senão, quase preto.
        self.titulos = self.primaria if _lum(self.primaria) < 0.18 else "#16191d"
        self.fundo_pagina = FUNDO_PAGINA
        self.suave = _clarear(self.primaria, 0.93)
        self.sobre_primaria = _sobre(self.primaria)
        self.sobre_acento = _sobre(self.acento)
        # A faixa escura do cabeçalho e do rodapé: a própria cor da marca se
        # for escura, senão um quase-preto.
        self.escuro = self.primaria if _lum(self.primaria) < 0.06 else "#15181c"
        fontes = ident.get("fontes") or {}
        self.fonte_titulos = nome_da_fonte(fontes.get("titulos")) or None
        self.fonte_texto = nome_da_fonte(fontes.get("texto")) or None
        logos = ident.get("logotipos") or {}
        self.logo = _url(logos.get("claro"))
        self.logo_escuro = _url(logos.get("escuro"))
        self.nome = ident.get("nome") or ""
        self.ident = ident
        self._img = img

    def no_fundo(self, cor: str) -> "_Tema":
        """F2 (04-12-2026): o mesmo tema sobre outro fundo do bloco. Num fundo escuro (Marca ou Escuro) os textos
        passam a claros e o acento/botão que não se leia sobre ele passa a branco."""
        if _lum(cor) >= 0.35:
            return self
        t = copy.copy(self)
        t.texto, t.titulos = "#e6e9ee", "#ffffff"
        if _contraste(t.acento, cor) < 3:
            t.acento, t.sobre_acento = "#ffffff", _sobre("#ffffff")
        if _contraste(t.primaria, cor) < 3:
            t.primaria, t.sobre_primaria = t.acento, _sobre(t.acento)
        return t

    def familia(self, titulos=False) -> str:
        f = self.fonte_titulos if titulos else self.fonte_texto
        base = "'Helvetica Neue', Helvetica, Arial, sans-serif"
        return f"'{f}', {base}" if f else base

    def img(self, u, w: int, h: Optional[int] = None) -> str:
        """O endereço da imagem à medida (`w`×`h` em píxeis reais, já com a
        densidade dos ecrãs de retina): recortada, nunca esticada."""
        u = _url(u)
        if not u:
            return ""
        if self._img:
            try:
                return self._img(u, w, h) or u
            except Exception:  # noqa: BLE001 — uma imagem nunca deita a mensagem abaixo
                return u
        if "images.pexels.com/" in u:
            return _pexels(u, w, h)
        return u

    def img_fundo(self, u, w: int) -> str:
        """A imagem para fundo de bloco (14-12-2026): inteira, sem corte prévio e sem a moldura lisa à volta."""
        u = _url(u)
        if not u:
            return ""
        if self._img:
            try:
                return self._img(u, w, None, aparar=True) or u
            except TypeError:
                return self.img(u, w)
            except Exception:  # noqa: BLE001
                return u
        return self.img(u, w)


def _sec(conteudo: str, fundo="#ffffff", padding=f"0 {LATERAL}px", extra="") -> str:
    return f'<mj-section background-color="{fundo}" padding="{padding}"{extra}>{conteudo}</mj-section>'


def _col(conteudo: str, largura=None, extra="") -> str:
    w = f' width="{largura}"' if largura else ""
    return f'<mj-column{w}{extra}>{conteudo}</mj-column>'


# F3 (04-12-2026): os textos podem ter negrito, itálico e ligações (orbit/marketing/rico.py, a única porta); as
# ligações escritas no texto são medidas como as outras — o `ir` da mensagem que está a ser desenhada.
_IR = contextvars.ContextVar("modelos_ir", default=None)


def _rico(texto) -> str:
    from orbit.marketing import rico
    return rico.desenhar(texto, _IR.get())


def _paragrafos_html(ps) -> str:
    return "".join(f'<p style="margin:0 0 16px">{_rico(p)}</p>' for p in ps)


# ── Peças ──────────────────────────────────────────────────────────────────

def _rotulo(t: _Tema, texto, alinhar="left", cor=None) -> str:
    if not texto:
        return ""
    return (f'<mj-text align="{alinhar}" font-size="12px" font-weight="700" letter-spacing="2px" '
            f'text-transform="uppercase" color="{cor or t.acento}" padding="0 0 10px">{_e(texto)}</mj-text>')


def _ligacoes_do_cabecalho(texto) -> list:
    """«Texto | endereço» por linha, até três."""
    saida = []
    for linha in str(texto or "").splitlines():
        if "|" in linha:
            r, u = (x.strip() for x in linha.split("|", 1))
            if r and _url(u):
                saida.append((r, u))
    return saida[:3]


def _cabecalho(t: _Tema, ident: dict, b: Optional[dict] = None, ir=None) -> str:
    """O cabeçalho da marca. F2 (04-12-2026): passa a bloco com variantes (o cliente troca o desenho, nunca o tira —
    D6): «Logótipo e site» (o de sempre), «Logótipo ao centro», «Logótipo e ligações», «Faixa da marca»."""
    b = b or {}
    variante = b.get("variante") or "Logótipo e site"
    ir = ir or (lambda u: u)
    site = _url((ident.get("contactos") or {}).get("site"))
    if site:
        rotulo_site = re.sub(r"^https?://(www\.)?", "", site).rstrip("/")
    if variante == "Faixa da marca":
        fundo = t.primaria
        logo = t.logo_escuro if _lum(fundo) < 0.35 else t.logo
        marca = (f'<mj-image src="{_e(logo)}" alt="{_e(t.nome)}" width="{_logo_largura(b, 140)}px" align="center" padding="0" />' if logo else
                 f'<mj-text align="center" font-size="24px" font-weight="800" color="{_sobre(fundo)}" padding="0" '
                 f'font-family="{t.familia(True)}">{_e(t.nome)}</mj-text>')
        return _sec(_col(marca), fundo, f"34px {LATERAL}px")
    livre = _cor_livre(b)   # 04-12-2026: cor de fundo escolhida no bloco
    escuro = bool(t.logo_escuro) and (not livre or _lum(livre) < 0.35)
    fundo = livre or (t.escuro if escuro else "#ffffff")
    logo = t.logo_escuro if escuro else t.logo
    cor_lig = "#c5cad1" if escuro else CINZA_SUAVE
    cor_esc = (_estilos(b).get("ligacoes") or {}).get("cor")   # 14-12-2026: cor das ligações escolhida no editor
    if _HEX.match(str(cor_esc or "")):
        cor_lig = cor_esc
    marca = (f'<mj-image src="{_e(logo)}" alt="{_e(t.nome)}" width="{_logo_largura(b, 120)}px" align="left" padding="0" />'
             if logo else
             f'<mj-text font-size="22px" font-weight="800" color="{_sobre(fundo) if escuro else t.titulos}" '
             f'padding="0" font-family="{t.familia(True)}">{_e(t.nome)}</mj-text>')
    direita = (f'<mj-text align="right" font-size="13px" padding="0"><a href="{_e(site)}" '
               f'style="color:{cor_lig};text-decoration:none">{_e(rotulo_site)} &rarr;</a></mj-text>'
               if site else "")
    larg = ("60%", "40%")
    if variante == "Logótipo e ligações":
        lig = _ligacoes_do_cabecalho(b.get("ligacoes"))
        if lig:
            direita = (f'<mj-text align="right" font-size="14px" font-weight="700" padding="0">'
                       + " &nbsp;&nbsp; ".join(f'<a href="{_e(ir(u))}" style="color:{cor_esc if _HEX.match(str(cor_esc or "")) else _sobre(fundo) if escuro else t.titulos};'
                                               f'text-decoration:none">{_e(r)}</a>' for r, u in lig)
                       + '</mj-text>')
            larg = ("40%", "60%")
    if variante == "Logótipo ao centro":
        miolo = (f'<mj-section background-color="{fundo}" padding="28px {LATERAL}px">'
                 + _col(marca.replace('align="left"', 'align="center"').replace("<mj-text ", '<mj-text align="center" ', 1)
                        if not logo else marca.replace('align="left"', 'align="center"'))
                 + '</mj-section>')
    else:
        miolo = (f'<mj-section background-color="{fundo}" padding="26px {LATERAL}px">'
                 + _col(marca, larg[0], ' vertical-align="middle"') + _col(direita, larg[1], ' vertical-align="middle"')
                 + '</mj-section>')
    return (_sec(_col('<mj-spacer height="4px" />'), t.acento, "0")
            + miolo
            + ("" if escuro else _sec(_col(f'<mj-divider border-width="1px" border-color="{LINHA}" padding="0" />'), "#ffffff", "0")))


def _titulo(t: _Tema, c: dict, tamanho=30, alinhar="left", fundo="#ffffff", cor=None, padding_topo=40) -> str:
    partes = [_rotulo(t, c.get("rotulo"), alinhar)]
    if c.get("titulo"):
        partes.append(f'<mj-text font-size="{tamanho}px" line-height="1.18" font-weight="800" '
                      f'letter-spacing="-0.4px" align="{alinhar}" color="{cor or t.titulos}" '
                      f'font-family="{t.familia(True)}" padding="0 0 12px">{_e(c["titulo"])}</mj-text>')
    if c.get("subtitulo"):
        partes.append(f'<mj-text font-size="18px" line-height="1.5" align="{alinhar}" '
                      f'color="{cor or t.texto}" padding="0">{_e(c["subtitulo"])}</mj-text>')
    if not "".join(partes):
        return ""
    return _sec(_col("".join(partes)), fundo, f"{padding_topo}px {LATERAL}px 8px")


def _texto(t: _Tema, c: dict, fundo="#ffffff", alinhar="left") -> str:
    ps = [p for p in c.get("paragrafos") or [] if str(p).strip()]
    if not ps:
        return ""
    return _sec(_col(f'<mj-text font-size="16px" line-height="1.7" align="{alinhar}" color="{t.texto}" '
                     f'padding="0">{_paragrafos_html(ps)}</mj-text>'), fundo, f"16px {LATERAL}px 4px")


# 14-12-2026: estilo de cada elemento escolhido no editor (painel do elemento, à maneira do Elementor). Cada bloco
# guarda em `estilos` (JSON) um dicionário por elemento — {"titulo": {"cor": "#…", "tamanho": 30, "fonte": "…",
# "peso": "Negrito", "italico": 1}, "botao_texto": {"cor": "#…", "cor_texto": "#…", "tamanho": "Grande",
# "cantos": "Pílula", "largura": "Toda a largura", "fonte": "…"}}. Sem estilos = o desenho de sempre.
_BLOCO_ACTUAL: contextvars.ContextVar = contextvars.ContextVar("orbit_bloco_actual", default=None)
_CSS_ELEMENTOS: contextvars.ContextVar = contextvars.ContextVar("orbit_css_elementos", default=None)
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
TAMANHOS_BOTAO = {"Pequeno": (14, "11px 24px"), "Médio": (16, "15px 34px"), "Grande": (18, "18px 42px")}
CANTOS_BOTAO = {"Retos": "0px", "Arredondados": "8px", "Pílula": "999px"}
FONTES_SEGURAS = {"Arial": "Arial, Helvetica, sans-serif", "Georgia": "Georgia, 'Times New Roman', serif",
                  "Verdana": "Verdana, Geneva, sans-serif", "Trebuchet MS": "'Trebuchet MS', Arial, sans-serif",
                  "Times New Roman": "'Times New Roman', Times, serif"}
ELEMENTOS_TEXTO = ("rotulo", "titulo", "subtitulo", "texto", "titulo_2", "texto_2")
ELEMENTOS_BOTAO = ("botao_texto", "botao_texto_2")
_EST_INI, _EST_MEIO, _EST_FIM = "\ue003", "\ue004", "\ue005"


def nome_da_fonte(f) -> str:
    """«Poppins (títulos)» ou «Open Sans (texto) — as do site.» → «Poppins» / «Open Sans» (o portal manda notas)."""
    return re.split(r"\s*[(—–;,]|\s+-\s+", str(f or "").strip())[0].strip()


def _estilos(b: dict | None) -> dict:
    e = (b or {}).get("estilos")
    if isinstance(e, str):
        try:
            e = json.loads(e) if e.strip() else {}
        except ValueError:
            e = {}
    return e if isinstance(e, dict) else {}


def _familia_escolhida(t: "_Tema", nome) -> str | None:
    nome = (nome or "").strip()
    if not nome:
        return None
    if nome in FONTES_SEGURAS:
        return FONTES_SEGURAS[nome]
    if nome == t.fonte_titulos:
        return t.familia(True)
    if nome == t.fonte_texto:
        return t.familia()
    return None


def _css_do_texto(t: "_Tema", e: dict) -> str:
    css = []
    if _HEX.match(str(e.get("cor") or "")):
        css.append(f"color:{e['cor']}")
    try:
        px = int(e.get("tamanho") or 0)
    except (TypeError, ValueError):
        px = 0
    if 8 <= px <= 96:
        css.append(f"font-size:{px}px;line-height:1.3")
    fam = _familia_escolhida(t, e.get("fonte"))
    if fam:
        css.append("font-family:" + fam.replace('"', "'"))
    if e.get("peso") in ("Normal", "Negrito"):
        css.append("font-weight:" + ("700" if e["peso"] == "Negrito" else "400"))
    if e.get("italico") in (1, "1", True):
        css.append("font-style:italic")
    esp = _espacamento(e)
    if esp is not None:
        css.append(f"letter-spacing:{esp}px")
    return ";".join(css)


def _espacamento(e: dict):
    """O espaçamento das letras escolhido no editor (px, de −5 a 20), ou None."""
    try:
        v = round(float(str(e.get("espacamento")).replace(",", ".")), 1)
    except (TypeError, ValueError):
        return None
    if not -5 <= v <= 20:
        return None
    return int(v) if v == int(v) else v


def _logo_largura(b: dict | None, omissao: int) -> int:
    """A largura do logótipo do cabeçalho/rodapé escolhida no editor (px, de 40 a 300)."""
    try:
        v = int(float((_estilos(b or {}).get("logo") or {}).get("largura") or 0))
    except (TypeError, ValueError):
        v = 0
    return v if 40 <= v <= 300 else omissao


def _aplicar_estilos(t: "_Tema", b: dict) -> dict:
    """Envolve cada texto com estilo numa marca de uso privado que no fim vira <span style="…"> (gerar)."""
    est, lista = _estilos(b), _CSS_ELEMENTOS.get()
    if not est or lista is None:
        return b
    b = dict(b)
    for campo in ELEMENTOS_TEXTO:
        css = _css_do_texto(t, est.get(campo) or {}) if b.get(campo) else ""
        if not css:
            continue
        lista.append(css)
        n = len(lista) - 1
        b[campo] = "\n\n".join(f"{_EST_INI}{n}{_EST_MEIO}{p}{_EST_FIM}" for p in _paragrafos(b[campo]))
    return b


def _estilo_botao(texto) -> dict:
    """O estilo do botão deste texto no bloco que se está a desenhar ({} fora do editor de blocos)."""
    b = _BLOCO_ACTUAL.get()
    if not b or not texto:
        return {}
    if texto == b.get("botao_texto_2") and texto != b.get("botao_texto"):
        campo = "botao_texto_2"
    elif texto == b.get("botao_texto"):
        campo = "botao_texto"
    else:
        return {}
    return dict(_estilos(b).get(campo) or {})


def _cor_escolhida(t: _Tema, e: dict, cor):
    return e["cor"] if _HEX.match(str(e.get("cor") or "")) else cor


def _botao_mj(t: _Tema, texto, url, ir, cor=None, alinhar="left", largura_total=False, contorno=False,
              tamanho=16, padding="0") -> str:
    if not (texto and _url(url)):
        return ""
    e = _estilo_botao(texto)
    cor = _cor_escolhida(t, e, cor) or t.primaria
    if e.get("largura") in ("Automática", "Toda a largura"):
        largura_total = e["largura"] == "Toda a largura"
    tamanho, interior = TAMANHOS_BOTAO.get(e.get("tamanho"), (tamanho, "15px 34px"))
    raio = CANTOS_BOTAO.get(e.get("cantos"), "8px")
    fundo, letra = ("transparent", cor) if contorno else (cor, _sobre(cor))
    if _HEX.match(str(e.get("cor_texto") or "")):
        letra = e["cor_texto"]
    borda = f' border="2px solid {cor}"' if contorno else ""
    largura = ' width="100%"' if largura_total else ""
    familia = (_familia_escolhida(t, e.get("fonte")) or t.familia(True)).replace('"', "'")
    peso = "400" if e.get("peso") == "Normal" else "700"
    extra = ' font-style="italic"' if e.get("italico") in (1, "1", True) else ""
    esp = _espacamento(e)
    if esp is not None:
        extra += f' letter-spacing="{esp}px"'
    return (f'<mj-button href="{_e(ir(url))}" background-color="{fundo}" color="{letra}"{borda}{largura} '
            f'font-size="{tamanho}px" font-weight="{peso}" border-radius="{raio}" inner-padding="{interior}" '
            f'align="{alinhar}" padding="{padding}" font-family="{familia}"{extra}>{_e(texto)}</mj-button>')


def _botao(t: _Tema, c: dict, ir, cor=None, alinhar="left", fundo="#ffffff") -> str:
    b = _botao_mj(t, c.get("cta_texto"), c.get("cta_url"), ir, cor, alinhar)
    return _sec(_col(b), fundo, f"20px {LATERAL}px 40px") if b else ""


def _imagem(t: _Tema, url, ir, ligar=None, margens=False, altura=None, alt="") -> str:
    """Uma fotografia a toda a largura, ou com margens e cantos redondos —
    recortada a 16:9 por omissão, para uma fotografia ao alto não ocupar o ecrã."""
    largura = LARGURA - (2 * LATERAL if margens else 0)
    altura = altura or int(largura * 9 / 16)
    src = t.img(url, largura * 2, altura * 2 if altura else None)
    if not src:
        return ""
    href = f' href="{_e(ir(ligar))}"' if _url(ligar) else ""
    raio = ' border-radius="12px"' if margens else ""
    return _sec(_col(f'<mj-image src="{_e(src)}" alt="{_e(alt)}"{href}{raio} padding="0" fluid-on-mobile="true" />'),
                "#ffffff", f"{'24px ' + str(LATERAL) + 'px 0' if margens else '0'}")


def _heroi(t: _Tema, c: dict, ir) -> str:
    """Fotografia larga com o título por cima. 14-12-2026 (pedido da Inês): a fotografia cobre sempre o bloco
    (inteira, sem corte prévio — o corte é o do «cover») e o texto fica directamente sobre ela, sem painel
    escuro. Sem fotografia, uma faixa na cor da marca."""
    img = t.img_fundo(c.get("imagem_topo"), LARGURA * 2)
    botao = _botao_mj(t, c.get("cta_texto"), c.get("cta_url"), ir, t.acento, "center", padding="18px 0 0")
    rot = _rotulo(t, c.get("rotulo"), "center", "#ffffff")
    titulo = (f'<mj-text align="center" font-size="38px" font-weight="800" line-height="1.12" letter-spacing="-0.6px" '
              f'color="#ffffff" font-family="{t.familia(True)}" padding="0 0 12px">{_e(c.get("titulo"))}</mj-text>'
              if c.get("titulo") else "")
    sub = (f'<mj-text align="center" font-size="18px" line-height="1.5" color="#eef0f3" padding="0">'
           f'{_e(c.get("subtitulo"))}</mj-text>' if c.get("subtitulo") else "")
    if not img:
        fundo = t.escuro
        return (f'<mj-section background-color="{fundo}" padding="64px {LATERAL}px">'
                + _col(rot + titulo + sub + botao) + '</mj-section>')
    return (f'<mj-section background-url="{_e(img)}" background-size="cover" background-position="center center" '
            f'background-repeat="no-repeat" background-color="{t.escuro}" padding="110px 46px">'
            f'{_col(rot + titulo + sub + botao)}</mj-section>')


def _faixa(t: _Tema, c: dict) -> str:
    """A faixa de promoção: o número grande na cor de acento."""
    d = c.get("destaque") or {}
    if not d.get("texto"):
        return ""
    sub = (f'<mj-text align="center" font-size="17px" font-weight="600" letter-spacing="0.5px" '
           f'color="{t.sobre_acento}" padding="6px 0 0">{_e(d.get("subtexto"))}</mj-text>' if d.get("subtexto") else "")
    return (f'<mj-section background-color="{t.acento}" padding="38px {LATERAL}px">'
            + _col(f'<mj-text align="center" font-size="58px" font-weight="900" line-height="1" letter-spacing="-1px" '
                   f'color="{t.sobre_acento}" font-family="{t.familia(True)}" padding="0">{_e(d["texto"])}</mj-text>{sub}')
            + '</mj-section>')


def _chamada(t: _Tema, c: dict, ir, imagem=None) -> str:
    """A faixa de chamada que fecha a mensagem: título, frase e botão sobre a
    cor escura da marca (ou sobre uma fotografia)."""
    if not (c.get("titulo") or c.get("cta_texto")):
        return ""
    titulo = (f'<mj-text align="center" font-size="28px" font-weight="800" line-height="1.2" color="#ffffff" '
              f'font-family="{t.familia(True)}" padding="0 0 10px">{_e(c.get("titulo"))}</mj-text>' if c.get("titulo") else "")
    texto = (f'<mj-text align="center" font-size="16px" line-height="1.6" color="#d9dde3" padding="0">'
             f'{_rico(c.get("texto"))}</mj-text>' if c.get("texto") else "")
    botao = _botao_mj(t, c.get("cta_texto"), c.get("cta_url"), ir, t.acento, "center", padding="22px 0 0")
    src = t.img_fundo(imagem, LARGURA * 2) if imagem else ""
    if src:   # 14-12-2026: a fotografia cobre o bloco e o texto fica sobre ela, sem painel
        return (f'<mj-section background-url="{_e(src)}" background-size="cover" background-position="center center" '
                f'background-repeat="no-repeat" background-color="{t.escuro}" padding="84px 46px">'
                f'{_col(titulo + texto + botao)}</mj-section>')
    return (f'<mj-section background-color="{t.escuro}" padding="54px {LATERAL}px">'
            + _col(titulo + texto + botao) + '</mj-section>')


def _preco(t: _Tema, p: dict, tamanho=18, alinhar="left") -> str:
    if not p.get("preco"):
        return ""
    antigo = (f' <span style="font-size:{tamanho - 4}px;font-weight:400;color:{CINZA_SUAVE};'
              f'text-decoration:line-through">{_e(p["preco_antigo"])}</span>' if p.get("preco_antigo") else "")
    return (f'<mj-text align="{alinhar}" font-size="{tamanho}px" font-weight="800" color="{t.titulos}" '
            f'padding="8px 0 0">{_e(p["preco"])}{antigo}</mj-text>')


def _cartao_produto(t: _Tema, p: dict, ir, colunas: int) -> str:
    lado = int((LARGURA - 2 * 28) / colunas) - 16
    src = t.img(p.get("imagem"), lado * 2, lado * 2)
    etiqueta = (f'<mj-text font-size="11px" font-weight="800" letter-spacing="1px" text-transform="uppercase" '
                f'padding="0 0 10px"><span style="background:{t.acento};color:{t.sobre_acento};padding:4px 9px;'
                f'border-radius:4px">{_e(p["etiqueta"])}</span></mj-text>' if p.get("etiqueta") else "")
    img = (f'<mj-image src="{_e(src)}" alt="{_e(p.get("nome"))}" href="{_e(ir(p.get("url")))}" '
           f'border-radius="8px" padding="0 0 14px" />' if src else "")
    desc = (f'<mj-text font-size="13px" line-height="1.5" color="{CINZA_SUAVE}" padding="6px 0 0">'
            f'{_e(p["descricao"])}</mj-text>' if p.get("descricao") else "")
    botao = _botao_mj(t, "Comprar" if p.get("preco") else "Ver mais", p.get("url"), ir, t.primaria,
                      largura_total=True, contorno=True, tamanho=14, padding="14px 0 0")
    return (f'<mj-column width="{100 / colunas:.3f}%" padding="0 8px 16px">'
            f'{etiqueta}{img}'
            f'<mj-text font-size="15px" font-weight="700" line-height="1.35" color="{t.titulos}" padding="0">'
            f'<a href="{_e(ir(p.get("url")))}" style="color:{t.titulos};text-decoration:none">{_e(p.get("nome"))}</a>'
            f'</mj-text>{desc}{_preco(t, p, 17)}{botao}</mj-column>')


def _grelha(t: _Tema, produtos: list, ir, colunas=3, fundo="#ffffff", maximo=6) -> str:
    ps = [p for p in produtos or [] if p.get("nome")][:maximo]
    if not ps:
        return ""
    colunas = min(colunas, len(ps)) if len(ps) < colunas else colunas
    linhas = []
    for i in range(0, len(ps), colunas):
        cols = "".join(_cartao_produto(t, p, ir, colunas) for p in ps[i:i + colunas])
        linhas.append(f'<mj-section background-color="{fundo}" padding="16px 28px 8px">{cols}</mj-section>')
    return "".join(linhas)


def _destaque_produto(t: _Tema, p: dict, c: dict, ir) -> str:
    """Fotografia grande de um lado, nome, preço e botão do outro."""
    if not p:
        return ""
    src = t.img(p.get("imagem"), 560, 560)
    img = (f'<mj-image src="{_e(src)}" alt="{_e(p.get("nome"))}" href="{_e(ir(p.get("url")))}" '
           f'padding="0" border-radius="12px" />' if src else "")
    texto = (_rotulo(t, c.get("rotulo") or p.get("etiqueta") or "Em destaque")
             + f'<mj-text font-size="28px" font-weight="800" line-height="1.15" letter-spacing="-0.4px" '
               f'color="{t.titulos}" font-family="{t.familia(True)}" padding="0 0 10px">{_e(p.get("nome"))}</mj-text>'
             + (f'<mj-text font-size="15px" line-height="1.6" color="{t.texto}" padding="0">'
                f'{_e(p["descricao"])}</mj-text>' if p.get("descricao") else "")
             + _preco(t, p, 24)
             + _botao_mj(t, c.get("cta_texto") or "Ver produto", p.get("url"), ir, t.acento, padding="18px 0 0"))
    return (f'<mj-section background-color="{t.suave}" padding="40px 28px">'
            f'<mj-column width="50%" padding="0 12px" vertical-align="middle">{img}</mj-column>'
            f'<mj-column width="50%" padding="0 12px" vertical-align="middle">{texto}</mj-column></mj-section>')


def _ligacao_texto(t: _Tema, b: dict, ir) -> str:
    """A ligação «Saber mais →» da «Imagem e texto», com o estilo escolhido para ela no editor (cor, letra, tamanho)."""
    e = _estilo_botao(b.get("botao_texto")) if b.get("botao_texto") else dict(_estilos(_BLOCO_ACTUAL.get()).get("botao_texto") or {})
    css = [f"color:{_cor_escolhida(t, e, None) or t.acento}", "text-decoration:none"]
    fam = _familia_escolhida(t, e.get("fonte"))
    if fam:
        css.append("font-family:" + fam.replace('"', "'"))
    if e.get("italico") in (1, "1", True):
        css.append("font-style:italic")
    if _espacamento(e) is not None:
        css.append(f"letter-spacing:{_espacamento(e)}px")
    px = {"Pequeno": 14, "Grande": 18}.get(e.get("tamanho"))
    peso = "400" if e.get("peso") == "Normal" else "700"
    return (f'<mj-text font-size="{px or 15}px" font-weight="{peso}" padding="4px 0 0"><a href="{_e(ir(b["url"]))}" '
            f'style="{";".join(css)}">{_e(b.get("botao_texto") or "Saber mais")} &rarr;</a></mj-text>')


def _imagem_texto(t: _Tema, b: dict, ir, fundo="#ffffff") -> str:
    """Imagem de um lado e texto do outro — o bloco de duas colunas das páginas."""
    src = t.img(b.get("imagem"), 540, 440)
    if not (src or b.get("titulo") or b.get("texto")):
        return ""
    img = (f'<mj-column width="50%" padding="0 12px" vertical-align="middle"><mj-image src="{_e(src)}" alt="{_e(b.get("alt"))}" '
           + (f'href="{_e(ir(b["url"]))}" ' if _url(b.get("url")) else "")
           + 'border-radius="12px" padding="0 0 18px" /></mj-column>') if src else ""
    texto = (_rotulo(t, b.get("rotulo"))
             + (f'<mj-text font-size="24px" font-weight="800" line-height="1.2" color="{t.titulos}" '
                f'font-family="{t.familia(True)}" padding="0 0 10px">{_e(b["titulo"])}</mj-text>' if b.get("titulo") else "")
             + (f'<mj-text font-size="15px" line-height="1.65" color="{t.texto}" padding="0">'
                f'{_paragrafos_html(_paragrafos(b.get("texto")))}</mj-text>' if b.get("texto") else "")
             + (_ligacao_texto(t, b, ir) if _url(b.get("url")) else ""))
    col_texto = f'<mj-column width="{"50%" if src else "100%"}" padding="0 12px" vertical-align="middle">{texto}</mj-column>'
    direita = b.get("posicao") == "Imagem à direita"
    direccao = ' direction="rtl"' if direita and src else ""
    return f'<mj-section background-color="{fundo}" padding="32px 28px"{direccao}>{img}{col_texto}</mj-section>'


def _icone(t: _Tema, n, i: dict, fundo) -> str:
    src = t.img(i.get("imagem"), 112, 112) if i.get("imagem") else ""
    if src:
        return f'<mj-image src="{_e(src)}" width="56px" alt="" border-radius="28px" padding="0 0 16px" />'
    return (f'<mj-text align="center" padding="0 0 16px"><span style="display:inline-block;width:52px;height:52px;'
            f'line-height:52px;border-radius:26px;background:{_clarear(t.acento, 0.86) if fundo == "#ffffff" else "#ffffff"};'
            f'color:{t.acento};font-weight:800;font-size:20px;font-family:Arial,sans-serif">{n}</span></mj-text>')


def _itens_colunas(t: _Tema, itens: list, ir, fundo="#ffffff") -> str:
    """Três colunas com ícone (imagem ou número), título e texto: serviços, razões."""
    its = [i for i in itens or [] if i.get("titulo")][:3]
    if not its:
        return ""
    largura = f"{100 / len(its):.3f}%"
    cols = []
    for n, i in enumerate(its, 1):
        ligacao = (f'<mj-text align="center" font-size="14px" padding="10px 0 0"><a href="{_e(ir(i["url"]))}" '
                   f'style="color:{t.acento};font-weight:700;text-decoration:none">Saber mais &rarr;</a></mj-text>'
                   if _url(i.get("url")) else "")
        cols.append(f'<mj-column width="{largura}" padding="0 12px 24px">{_icone(t, n, i, fundo)}'
                    f'<mj-text align="center" font-size="18px" font-weight="800" color="{t.titulos}" '
                    f'font-family="{t.familia(True)}" padding="0 0 8px">{_e(i["titulo"])}</mj-text>'
                    f'<mj-text align="center" font-size="14px" line-height="1.6" color="{t.texto}" padding="0">'
                    f'{_e(i.get("texto"))}</mj-text>{ligacao}</mj-column>')
    return f'<mj-section background-color="{fundo}" padding="32px 22px 12px">{"".join(cols)}</mj-section>'


def _numeros(t: _Tema, itens: list, fundo="#ffffff") -> str:
    """Três números grandes com a legenda por baixo (o título de cada item é o
    número, o texto é a legenda)."""
    its = [i for i in itens or [] if i.get("titulo")][:3]
    if not its:
        return ""
    largura = f"{100 / len(its):.3f}%"
    cols = "".join(
        f'<mj-column width="{largura}" padding="0 8px">'
        f'<mj-text align="center" font-size="40px" font-weight="900" letter-spacing="-1px" color="{t.acento}" '
        f'font-family="{t.familia(True)}" padding="0 0 4px">{_e(i["titulo"])}</mj-text>'
        f'<mj-text align="center" font-size="14px" line-height="1.5" color="{t.texto}" padding="0">{_e(i.get("texto"))}</mj-text>'
        f'</mj-column>' for i in its)
    return (f'<mj-section background-color="{fundo}" padding="36px 28px" border-top="1px solid {LINHA}" '
            f'border-bottom="1px solid {LINHA}">{cols}</mj-section>')


def _lista_artigos(t: _Tema, itens: list, ir) -> str:
    """Cartões de artigo: fotografia à esquerda, título, resumo e «Ler artigo»."""
    linhas = []
    for i in [i for i in itens or [] if i.get("titulo")][:5]:
        src = t.img(i.get("imagem"), 400, 300)
        img = (f'<mj-column width="38%" padding="0 16px 0 0" vertical-align="middle"><mj-image src="{_e(src)}" alt="" '
               f'href="{_e(ir(i.get("url")))}" padding="0" border-radius="10px" /></mj-column>' if src else "")
        ler = (f'<mj-text font-size="14px" padding="10px 0 0"><a href="{_e(ir(i["url"]))}" '
               f'style="color:{t.acento};font-weight:700;text-decoration:none">Ler artigo &rarr;</a></mj-text>'
               if _url(i.get("url")) else "")
        linhas.append(f'<mj-section background-color="#ffffff" padding="18px {LATERAL}px">{img}'
                      f'<mj-column width="{"62%" if img else "100%"}" vertical-align="middle">'
                      f'<mj-text font-size="19px" font-weight="800" line-height="1.3" color="{t.titulos}" padding="0 0 6px" '
                      f'font-family="{t.familia(True)}">{_e(i["titulo"])}</mj-text>'
                      f'<mj-text font-size="14px" line-height="1.6" color="{t.texto}" padding="0">'
                      f'{_e(i.get("texto"))}</mj-text>{ler}</mj-column></mj-section>')
    return "".join(linhas)


def _evento(t: _Tema, c: dict) -> str:
    ev = c.get("evento") or {}
    campos = [(r, ev.get(k)) for r, k in (("Data", "data"), ("Hora", "hora"), ("Local", "local")) if ev.get(k)]
    if not campos:
        return ""
    cols = "".join(f'<mj-column padding="0 8px"><mj-text align="center" font-size="11px" font-weight="700" '
                   f'color="{_misturar(t.sobre_primaria, t.primaria, 0.35)}" '
                   f'text-transform="uppercase" letter-spacing="2px" padding="0">{_e(r)}</mj-text>'
                   f'<mj-text align="center" font-size="20px" font-weight="800" color="{t.sobre_primaria}" '
                   f'padding="6px 0 0">{_e(v)}</mj-text></mj-column>' for r, v in campos)
    return f'<mj-section background-color="{t.primaria}" padding="28px 28px">{cols}</mj-section>'


def _testemunho(t: _Tema, b: dict) -> str:
    if not b.get("texto"):
        return ""
    src = t.img(b.get("imagem"), 128, 128)
    foto = (f'<mj-image src="{_e(src)}" width="64px" alt="{_e(b.get("alt"))}" border-radius="32px" padding="20px 0 10px" />' if src else "")
    quem = (f'<mj-text align="center" font-size="15px" font-weight="800" color="{t.titulos}" padding="{"0" if src else "18px 0 0"}">'
            f'{_e(b.get("titulo"))}</mj-text>' if b.get("titulo") else "")
    cargo = (f'<mj-text align="center" font-size="13px" color="{CINZA_SUAVE}" padding="2px 0 0">{_e(b["subtitulo"])}</mj-text>'
             if b.get("subtitulo") else "")
    return (f'<mj-section background-color="{t.suave}" padding="44px 56px">'
            + _col(f'<mj-text align="center" font-size="56px" line-height="0.6" color="{t.acento}" '
                   f'font-family="Georgia, serif" padding="10px 0 6px">&ldquo;</mj-text>'
                   f'<mj-text align="center" font-size="19px" line-height="1.6" font-style="italic" color="{t.titulos}" '
                   f'font-family="Georgia, \'Times New Roman\', serif" padding="0">{_rico(b["texto"])}</mj-text>'
                   f'{foto}{quem}{cargo}')
            + '</mj-section>')


def _galeria(t: _Tema, imagens: list, ir, ligar=None, alt="") -> str:
    srcs = [u for u in imagens if _url(u)][:3]
    if not srcs:
        return ""
    n = len(srcs)
    lado = int((LARGURA - 2 * 28) / n) - 12
    href = f' href="{_e(ir(ligar))}"' if _url(ligar) else ""
    cols = "".join(f'<mj-column width="{100 / n:.3f}%" padding="0 6px"><mj-image src="{_e(t.img(u, lado * 2, int(lado * 2 * (0.75 if n > 1 else 0.56))))}" '
                   f'alt="{_e(alt)}"{href} border-radius="10px" padding="0" /></mj-column>' for u in srcs)
    return f'<mj-section background-color="#ffffff" padding="16px 28px">{cols}</mj-section>'


def _cupao(t: _Tema, b: dict) -> str:
    if not b.get("titulo"):
        return ""
    return (f'<mj-section background-color="#ffffff" padding="24px {LATERAL}px">'
            f'<mj-column border="2px dashed {t.acento}" border-radius="12px" padding="26px 20px" background-color="{_clarear(t.acento, 0.94)}">'
            + _rotulo(t, b.get("rotulo") or "O seu código", "center")
            + f'<mj-text align="center" font-size="32px" font-weight="900" letter-spacing="4px" color="{t.titulos}" '
              f'font-family="\'Courier New\', Courier, monospace" padding="0">{_e(b["titulo"])}</mj-text>'
            + (f'<mj-text align="center" font-size="15px" line-height="1.5" color="{t.texto}" padding="10px 0 0">'
               f'{_rico(b["texto"])}</mj-text>' if b.get("texto") else "")
            + (f'<mj-text align="center" font-size="12px" color="{CINZA_SUAVE}" padding="8px 0 0">{_e(b["subtitulo"])}</mj-text>'
               if b.get("subtitulo") else "")
            + '</mj-column></mj-section>')


def _assinatura(t: _Tema, c: dict) -> str:
    if not c.get("assinatura"):
        return ""
    return _sec(_col(f'<mj-text font-size="16px" line-height="1.6" color="{t.texto}" padding="0">'
                     f'{_rico(c["assinatura"])}</mj-text>'), "#ffffff", f"8px {LATERAL}px 40px")


def _separador(t: _Tema) -> str:
    return _sec(_col(f'<mj-divider border-width="1px" border-color="{LINHA}" padding="0" />'), "#ffffff", f"20px {LATERAL}px")


def _espaco(altura=28, fundo="#ffffff") -> str:
    return _sec(_col(f'<mj-spacer height="{altura}px" />'), fundo, "0")


_REDES = {"facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn",
          "youtube": "YouTube", "tiktok": "TikTok", "x": "X", "pinterest": "Pinterest"}


def _rodape(t: _Tema, ident: dict, motivo: str, remover: str, legal_texto: str, b: Optional[dict] = None) -> str:
    """O rodapé legal: a identificação e o «Deixar de receber» estão sempre lá (trancados). F2 (04-12-2026): variante
    «Compacto» — sem logótipo nem redes, só os contactos e a parte legal."""
    compacto = (b or {}).get("variante") == "Compacto"
    # 14-12-2026: a cor de fundo do bloco passa a contar (era ignorada), e a do texto e o logótipo escolhem-se
    escuro_f = _cor_livre(b) or t.escuro
    claro = _lum(escuro_f) >= 0.5
    cor_txt = (_estilos(b or {}).get("texto") or {}).get("cor")
    cor_txt = cor_txt if _HEX.match(str(cor_txt or "")) else ("#4a4f57" if claro else "#aab0b9")
    cor_pil = "#22303d" if claro else "#ffffff"
    redes = {} if compacto else (ident.get("redes") or {})
    pilulas = "&nbsp; ".join(
        f'<a href="{_e(u)}" style="display:inline-block;color:{cor_pil};text-decoration:none;font-weight:700;'
        f'font-size:12px;letter-spacing:0.5px;border:1px solid {_misturar(escuro_f, cor_pil, 0.3)};border-radius:20px;padding:6px 14px;margin:0 0 6px">{n}</a>'
        for k, n in _REDES.items() if _url(u := redes.get(k)))
    cont = ident.get("contactos") or {}
    contactos = " &nbsp;·&nbsp; ".join(_e(v) for v in (cont.get("telefone"), cont.get("email"),
                                                        re.sub(r"^https?://(www\.)?", "", cont.get("site") or "").rstrip("/")) if v)
    logo = (t.logo if claro else t.logo_escuro) or ""
    marca = "" if compacto else (f'<mj-image src="{_e(logo)}" alt="{_e(t.nome)}" width="{_logo_largura(b, 100)}px" padding="0 0 18px" />' if logo else
             f'<mj-text align="center" font-size="18px" font-weight="800" color="{cor_pil}" padding="0 0 14px">{_e(t.nome)}</mj-text>')
    faixa = (f'<mj-section background-color="{escuro_f}" padding="{"26px" if compacto else "40px"} {LATERAL}px {"24px" if compacto else "34px"}">'
             + _col(marca
                    + (f'<mj-text align="center" padding="0 0 12px">{pilulas}</mj-text>' if pilulas else "")
                    + (f'<mj-text align="center" font-size="13px" line-height="1.6" color="{cor_txt}" padding="0">{contactos}</mj-text>'
                       if contactos else "")
                    # A identificação legal (nome, morada, NIF) fica na faixa da
                    # marca, por baixo de um filete — decisão do utilizador de
                    # 04-10-2026: fora dela fica só o aviso de remoção.
                    + (f'<mj-divider border-width="1px" border-color="{_misturar(escuro_f, cor_pil, 0.14)}" '
                       f'padding="20px 60px 16px" />'
                       f'<mj-text align="center" font-size="12px" line-height="1.7" color="{cor_txt}" padding="0">'
                       f'{_e(legal_texto).replace(chr(10), "<br>")}</mj-text>' if legal_texto else ""))
             + '</mj-section>')
    return (faixa
            + _sec(_col(f'<mj-text align="center" font-size="12px" line-height="1.7" color="#8a9099" padding="0">'
                        f'{_e(motivo)} '
                        f'<a href="{_e(remover)}" style="color:#6b717a;text-decoration:underline">Deixar de receber</a>.'
                        f'</mj-text>'), t.fundo_pagina, f"20px {LATERAL}px 32px"))


# ── Blocos novos da F2 (04-12-2026) ─────────────────────────────────────────

_REDES_MJML = {"facebook": "facebook-noshare", "instagram": "instagram-noshare", "linkedin": "linkedin-noshare",
               "youtube": "youtube-noshare", "x": "x-noshare", "pinterest": "pinterest-noshare"}


def _redes_sociais(t: _Tema, ident: dict, b: dict, ir, fundo="#ffffff") -> str:
    """As redes da identidade da marca. «Ícones» (os ícones do MJML na cor da marca; o TikTok, que não tem ícone,
    vai como texto) ou «Pílulas» (só texto, como no rodapé)."""
    redes = [(k, n, u) for k, n in _REDES.items() if _url(u := (ident.get("redes") or {}).get(k))]
    if not redes:
        return ""
    alinhar = {"Centro": "center", "Direita": "right"}.get(b.get("alinhar") or "Centro", "left")
    cor = t.primaria if _contraste(t.primaria, fundo) >= 3 else _sobre(fundo)
    if (b.get("variante") or "Ícones") == "Ícones":
        icones = "".join(f'<mj-social-element name="{_REDES_MJML[k]}" href="{_e(ir(u))}" background-color="{cor}" '
                         f'alt="{n}"></mj-social-element>' for k, n, u in redes if k in _REDES_MJML)
        resto = [(k, n, u) for k, n, u in redes if k not in _REDES_MJML]
        corpo = (f'<mj-social mode="horizontal" align="{alinhar}" icon-size="30px" border-radius="15px" '
                 f'inner-padding="6px" padding="0" font-family="{t.familia()}">{icones}</mj-social>' if icones else "")
        if resto:
            corpo += (f'<mj-text align="{alinhar}" font-size="13px" font-weight="700" padding="8px 0 0">'
                      + " &nbsp;·&nbsp; ".join(f'<a href="{_e(ir(u))}" style="color:{cor};text-decoration:none">{n}</a>'
                                              for k, n, u in resto) + '</mj-text>')
    else:
        corpo = (f'<mj-text align="{alinhar}" padding="0">'
                 + "&nbsp; ".join(f'<a href="{_e(ir(u))}" style="display:inline-block;color:{cor};text-decoration:none;'
                                  f'font-weight:700;font-size:12px;letter-spacing:0.5px;border:1px solid {cor};'
                                  f'border-radius:20px;padding:6px 14px;margin:0 0 6px">{n}</a>' for k, n, u in redes)
                 + '</mj-text>')
    return _sec(_col(corpo), fundo, f"24px {LATERAL}px")


def _coluna(t: _Tema, titulo, texto, botao, url, imagem, ir, alinhar="left", alt="") -> str:
    src = t.img(imagem, 520, 340) if imagem else ""
    partes = ((f'<mj-image src="{_e(src)}" alt="{_e(alt)}" border-radius="10px" padding="0 0 16px"'
               + (f' href="{_e(ir(url))}"' if _url(url) else "") + ' />') if src else "")
    if titulo:
        partes += (f'<mj-text align="{alinhar}" font-size="20px" font-weight="800" line-height="1.25" color="{t.titulos}" '
                   f'font-family="{t.familia(True)}" padding="0 0 8px">{_e(titulo)}</mj-text>')
    if texto:
        partes += (f'<mj-text align="{alinhar}" font-size="15px" line-height="1.65" color="{t.texto}" padding="0">'
                   f'{_paragrafos_html(_paragrafos(texto))}</mj-text>')
    if _url(url) and botao:
        partes += (f'<mj-text align="{alinhar}" font-size="15px" font-weight="700" padding="2px 0 0"><a href="{_e(ir(url))}" '
                   f'style="color:{t.acento};text-decoration:none">{_e(botao)} &rarr;</a></mj-text>')
    return partes


def _duas_colunas(t: _Tema, b: dict, ir, fundo="#ffffff") -> str:
    """Duas colunas de tipos fixos (nunca paginação livre): texto|texto, ou imagem+texto em cada coluna. No
    telemóvel ficam uma por baixo da outra."""
    com_imagens = b.get("variante") == "Imagem e texto em cada coluna"
    alinhar = {"Centro": "center", "Direita": "right"}.get(b.get("alinhar"), "left")
    a = _coluna(t, b.get("titulo"), b.get("texto"), b.get("botao_texto"), b.get("url"),
                b.get("imagem") if com_imagens else None, ir, alinhar, b.get("alt"))
    d = _coluna(t, b.get("titulo_2"), b.get("texto_2"), b.get("botao_texto_2"), b.get("url_2"),
                b.get("imagem_2") if com_imagens else None, ir, alinhar, b.get("alt"))
    if not (a or d):
        return ""
    return (f'<mj-section background-color="{fundo}" padding="28px 28px 12px">'
            f'<mj-column width="50%" padding="0 12px 20px">{a}</mj-column>'
            f'<mj-column width="50%" padding="0 12px 20px">{d}</mj-column></mj-section>')


def _id_youtube(u: str) -> str:
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/)|youtu\.be/)([\w-]{11})", u or "")
    return m.group(1) if m else ""


def _video(t: _Tema, b: dict, ir, fundo="#ffffff") -> str:
    """Nenhum programa de email reproduz vídeo: é a imagem de capa com ▶ e a ligação para o vídeo. Sem capa e com
    um endereço do YouTube, usa a miniatura do próprio YouTube (recortada a 16:9)."""
    url = _url(b.get("url"))
    if not url:
        return ""
    capa = b.get("imagem") or (f"https://img.youtube.com/vi/{_id_youtube(url)}/hqdefault.jpg" if _id_youtube(url) else "")
    largura = LARGURA
    src = t.img(capa, largura * 2, int(largura * 9 / 16) * 2) if capa else ""
    play = (f'<mj-text align="center" padding="0"><a href="{_e(ir(url))}" style="display:inline-block;width:76px;height:76px;'
            f'line-height:76px;border-radius:38px;background:rgba(12,14,18,0.72);color:#ffffff;font-size:30px;'
            f'text-decoration:none;font-family:Arial,sans-serif">&#9654;</a></mj-text>')
    altura_v = int(largura * 9 / 16)
    pad = max(20, (altura_v - 76) // 2)
    if src:
        quadro = (f'<mj-section background-url="{_e(src)}" background-size="cover" background-position="center center" '
                  f'background-repeat="no-repeat" background-color="{t.escuro}" padding="{pad}px 20px">'
                  f'{_col(play)}</mj-section>')
    else:
        quadro = _sec(_col(play), t.escuro, f"{pad}px 20px")
    legenda = ""
    if b.get("titulo"):
        legenda = _sec(_col(f'<mj-text align="center" font-size="17px" font-weight="700" padding="0">'
                            f'<a href="{_e(ir(url))}" style="color:{t.titulos};text-decoration:none">{_e(b["titulo"])} &rarr;</a>'
                            f'</mj-text>'), fundo, f"14px {LATERAL}px 0")
    return quadro + legenda


def _dois_botoes(t: _Tema, b: dict, ir, fundo="#ffffff") -> str:
    """Dois botões lado a lado (comprar / saber mais); no telemóvel um por baixo do outro."""
    alinhar = {"Centro": "center", "Direita": "right"}.get(b.get("alinhar") or "Centro", "left")
    segundo_cheio = b.get("variante") == "Dois cheios"
    b1 = _botao_mj(t, b.get("botao_texto"), b.get("url"), ir, alinhar="center", padding="0 0 12px")
    b2 = _botao_mj(t, b.get("botao_texto_2"), b.get("url_2"), ir, t.acento if segundo_cheio else None, "center",
                   contorno=not segundo_cheio, padding="0 0 12px")
    if not (b1 or b2):
        return ""
    if not (b1 and b2):
        return _sec(_col((b1 or b2).replace('align="center"', f'align="{alinhar}"', 1)), fundo, f"20px {LATERAL}px 28px")
    a1, a2 = {"center": ("right", "left"), "left": ("left", "left"), "right": ("right", "right")}[alinhar]
    b1 = b1.replace('align="center"', 'align="%s"' % a1, 1)
    b2 = b2.replace('align="center"', 'align="%s"' % a2, 1)
    return (f'<mj-section background-color="{fundo}" padding="20px {LATERAL}px 28px">'
            f'<mj-column width="50%" padding="0 6px">{b1}</mj-column>'
            f'<mj-column width="50%" padding="0 6px">{b2}</mj-column>'
            f'</mj-section>')


# ── Os doze ────────────────────────────────────────────────────────────────

def _corpo(chave: str, t: _Tema, c: dict, ir) -> str:
    """Cada modelo é a sua sequência de blocos (a mesma que «Montar a partir
    do modelo» põe no editor)."""
    return _desenhar(t, blocos_do_modelo(chave, c), c, ir)


def _classe(mjml: str, classe: str) -> str:
    """Junta `classe` ao css-class de todas as secções de um bloco."""
    def um(m):
        tag = m.group(0)
        if 'css-class="' in tag:
            return tag.replace('css-class="', f'css-class="{classe} ', 1)
        return tag.replace(m.group(1), f'{m.group(1)} css-class="{classe}"', 1)
    return re.sub(r"(<mj-section)\b[^>]*>", um, mjml)


def _marcar(mjml: str, classe: str) -> str:
    """Modo de edição (F0 do editor de arrastar, 03-12-2026): põe a classe do
    bloco em todas as secções que ele desenha, para o editor as encontrar na
    tela. Nunca usado no email que sai."""
    return _classe(mjml, classe)


# F3 (04-12-2026): no modo de edição cada texto do bloco vai marcado, para se escrever no próprio email (duplo clique
# na tela). As marcas são caracteres de uso privado que atravessam o MJML e no fim viram
# <span data-campo="<bloco>:<campo>[:<parágrafo>]">; nunca no email que sai.
_INI, _MEIO, _FIM = "\ue000", "\ue001", "\ue002"
CAMPOS_NO_SITIO = ("rotulo", "titulo", "subtitulo", "botao_texto", "titulo_2", "botao_texto_2")
TEXTOS_NO_SITIO = ("texto", "texto_2")


_QUEBRA = "\ue006"
CAMPOS_COM_QUEBRA = ("rotulo", "titulo", "subtitulo", "titulo_2")


def _quebras(b: dict) -> dict:
    """15-12-2026: quebras de linha nos títulos (Enter no editor). Atravessam o MJML como um carácter de uso privado."""
    if not any("\n" in str(b.get(c) or "") for c in CAMPOS_COM_QUEBRA):
        return b
    b = dict(b)
    for c in CAMPOS_COM_QUEBRA:
        if b.get(c) and "\n" in str(b[c]):
            b[c] = _QUEBRA.join(x.strip() for x in str(b[c]).split("\n") if x.strip())
    return b


def _marcar_campos(i: int, b: dict) -> dict:
    b = dict(b)
    for campo in CAMPOS_NO_SITIO:
        if b.get(campo) and "\n" not in str(b[campo]):
            b[campo] = f"{_INI}{i}:{campo}{_MEIO}{b[campo]}{_FIM}"
    for campo in TEXTOS_NO_SITIO:
        if b.get(campo):
            ps = _paragrafos(b[campo])
            b[campo] = "\n\n".join(f"{_INI}{i}:{campo}:{k}{_MEIO}{p}{_FIM}" for k, p in enumerate(ps))
    return b


def _desmarcar(h: str) -> str:
    h = re.sub(_INI + "([0-9]+:[a-z_0-9]+(?::[0-9]+)?)" + _MEIO, r'<span data-campo="\1">', h)
    return h.replace(_FIM, "</span>")


# F2 (04-12-2026): cabeçalho e rodapé passam a blocos com variantes, mas desenham-se sempre no topo e no fundo.
FIXOS = ("Cabeçalho", "Rodapé")


def _vazio_na_tela(t: _Tema, b: dict) -> str:
    """Só no editor: o lugar de um bloco que não aparece no email, com o motivo. Nunca no email que sai."""
    tipo = b.get("tipo") or "Bloco"
    if tipo == "Redes sociais":
        porque = "Sem endereços das redes na Identidade de Marca (portal). Assim que houver, aparecem aqui."
    elif tipo in ("Produtos", "Produto em destaque"):
        porque = "Sem produtos para mostrar com esta escolha."
    else:
        porque = "Falta preencher — não aparece no email."
    return _sec(_col(f'<mj-text align="center" padding="0"><div style="border:2px dashed #b8c2cc;border-radius:10px;'
                     f'padding:10px 14px;color:#6b7280;font-size:13px;line-height:1.4;background:#f7f9fa">'
                     f'<b style="color:#374151">{_e(tipo)}</b><br>{_e(porque)}</div></mj-text>'),
                "#ffffff", f"6px {LATERAL}px")


def _desenhar(t: _Tema, blocos: list, c: dict, ir, edicao: bool = False) -> str:
    """Os blocos pela ordem. Depois de um «Produto em destaque», as grelhas
    seguintes deixam de fora o produto que ele já mostrou."""
    saida, mostrados = [], set()
    for i, b in enumerate(blocos):
        if b.get("tipo") in FIXOS:
            continue
        # F1b (03-12-2026): um bloco de produtos com a sua própria escolha na loja traz `_produtos`;
        # um produto já mostrado mais acima no mesmo email não se repete.
        if b.get("_produtos") is not None:
            b = {**b, "_produtos": [p for p in b["_produtos"] if p.get("url") not in mostrados]}
        h = _bloco(t, b, c, ir)
        if edicao and not h.strip():
            # 14-12-2026: na tela, um bloco que não sai no email (falta preencher) fica à vista, para se escolher
            saida.append(_marcar(_vazio_na_tela(t, b), f"ob ob-{i} ob-falta"))
            continue
        saida.append(_marcar(h, f"ob ob-{i}") if edicao else h)
        if b.get("_produtos") is not None:
            usados = b["_produtos"][:1] if b.get("tipo") == "Produto em destaque" else b["_produtos"][:int(b.get("maximo") or 6)]
            mostrados.update(p.get("url") for p in usados)
        elif b.get("tipo") == "Produto em destaque" and c.get("produtos"):
            c = {**c, "produtos": c["produtos"][1:]}
    return "".join(saida)


# ── O editor de blocos ────────────────────────────────────────────────────
#
# Os doze modelos são sequências fixas destes blocos. O editor deixa a
# sequência na mão de quem escreve — acrescentar, tirar, reordenar — sem lhe
# dar a paginação: cada bloco usa as mesmas peças, com as cores, fontes e
# logótipo da marca. Decisão do utilizador de 03-10-2026: blocos estruturados
# dentro da marca, não um editor livre de arrastar e largar.

def _paragrafos(texto) -> list:
    return [p.strip() for p in str(texto or "").split("\n\n") if p.strip()]


# Os fundos da paleta da marca (D4) e os blocos que só aceitam os claros (têm cartões ou cores próprias por dentro).
FUNDOS = ("Branco", "Suave", "Marca", "Escuro")
SO_FUNDOS_CLAROS = ("Produtos", "Produto em destaque", "Vantagens em colunas", "Números", "Lista de artigos",
                    "Cupão", "Testemunho", "Evento", "Galeria")
ESPACOS = {"Pequeno": 12, "Médio": 28, "Grande": 48}
VARIANTES = {
    "Cabeçalho": ["Logótipo e site", "Logótipo ao centro", "Logótipo e ligações", "Faixa da marca"],
    "Rodapé": ["Completo", "Compacto"],
    "Botão": ["Cheio", "Contorno", "Toda a largura"],
    "Dois botões": ["Cheio e contorno", "Dois cheios"],
    "Duas colunas": ["Texto e texto", "Imagem e texto em cada coluna"],
    "Redes sociais": ["Ícones", "Pílulas"],
}


def _cor_do_fundo(t: _Tema, b: dict) -> str:
    f = b.get("fundo") or "Branco"
    if b.get("tipo") in SO_FUNDOS_CLAROS and f in ("Marca", "Escuro"):
        f = "Suave"
    return {"Suave": t.suave, "Marca": t.primaria, "Escuro": t.escuro}.get(f, "#ffffff")


def _cor_livre(b: dict | None) -> str | None:
    """04-12-2026: a «Cor de fundo» livre do bloco (hex), ou None. Nos blocos com cartões só as claras."""
    cor = ((b or {}).get("cor_fundo") or "").strip()
    if not re.match(r"^#[0-9a-fA-F]{6}$", cor):
        return None
    if (b or {}).get("tipo") in SO_FUNDOS_CLAROS and _lum(cor) < 0.35:
        return None
    return cor


def _com_cor(t: _Tema, cor: str | None, tipo: str | None = None) -> _Tema:
    """O tema com a cor de fundo escolhida nos blocos que pintam o próprio fundo (herói sem fotografia, faixas,
    cabeçalho e rodapé escuros)."""
    if not cor:
        return t
    n = copy.copy(t)
    n.escuro = cor
    if tipo == "Faixa de destaque":
        n.acento, n.sobre_acento = cor, _sobre(cor)
    if tipo == "Cabeçalho":
        n.primaria, n.sobre_primaria = cor, _sobre(cor)
    return n


def _bloco(t: _Tema, b: dict, c: dict, ir) -> str:
    """Um bloco com o estilo da F2 (04-12-2026) por cima: fundo da paleta da marca (os textos passam a claros num
    fundo escuro), espaço por cima e por baixo em degraus fixos, e esconder no telemóvel ou no computador. Campos
    vazios = o desenho de sempre, por isso as campanhas antigas não mudam."""
    livre = _cor_livre(b)
    fundo = livre or _cor_do_fundo(t, b)
    tb = _com_cor(t, livre, b.get("tipo")).no_fundo(fundo)
    b = _aplicar_estilos(tb, b)
    marca_bloco = _BLOCO_ACTUAL.set(b)
    try:
        h = _bloco_corpo(tb, b, c, ir, fundo)
    finally:
        _BLOCO_ACTUAL.reset(marca_bloco)
    if not h:
        return ""
    if fundo != "#ffffff":
        h = h.replace('<mj-section background-color="#ffffff"', f'<mj-section background-color="{fundo}"')
    if ESPACOS.get(b.get("espaco_cima")):
        h = _espaco(ESPACOS[b["espaco_cima"]], fundo) + h
    if ESPACOS.get(b.get("espaco_baixo")):
        h = h + _espaco(ESPACOS[b["espaco_baixo"]], fundo)
    esconder = {"No telemóvel": "ob-esc-tel", "No computador": "ob-esc-pc"}.get(b.get("esconder_em"))
    return _classe(h, esconder) if esconder else h


def _bloco_corpo(t: _Tema, b: dict, c: dict, ir, fundo: str = "#ffffff") -> str:
    tipo = b.get("tipo")
    alinhar = {"Centro": "center", "Direita": "right"}.get(b.get("alinhar"), "left")
    ps = b["_produtos"] if b.get("_produtos") is not None else (c.get("produtos") or [])
    if tipo == "Título":
        return _titulo(t, {"rotulo": b.get("rotulo"), "titulo": b.get("titulo"), "subtitulo": b.get("subtitulo")},
                       30, alinhar, fundo)
    if tipo == "Texto":
        return _texto(t, {"paragrafos": _paragrafos(b.get("texto"))}, fundo, alinhar)
    if tipo == "Botão":
        cor = t.acento if b.get("cor_botao") == "Destaque" else None
        v = b.get("variante") or "Cheio"
        if v == "Cheio":
            return _botao(t, {"cta_texto": b.get("botao_texto"), "cta_url": b.get("url")}, ir, cor, alinhar, fundo)
        h = _botao_mj(t, b.get("botao_texto"), b.get("url"), ir, cor, alinhar,
                      largura_total=v == "Toda a largura", contorno=v == "Contorno")
        return _sec(_col(h), fundo, f"20px {LATERAL}px 40px") if h else ""
    if tipo == "Dois botões":
        return _dois_botoes(t, b, ir, fundo)
    if tipo == "Duas colunas":
        return _duas_colunas(t, b, ir, fundo)
    if tipo == "Vídeo":
        return _video(t, b, ir, fundo)
    if tipo == "Redes sociais":
        return _redes_sociais(t, t.ident or {}, b, ir, fundo)
    if tipo == "Imagem":
        return _imagem(t, b.get("imagem"), ir, b.get("url"), margens=b.get("margens") == "Com margens", alt=b.get("alt") or "")
    if tipo == "Imagem com título":
        d = {"rotulo": b.get("rotulo"), "imagem_topo": b.get("imagem"), "titulo": b.get("titulo"),
             "subtitulo": b.get("subtitulo"), "cta_texto": b.get("botao_texto"), "cta_url": b.get("url")}
        return _heroi(t, d, ir)
    if tipo == "Imagem e texto":
        return _imagem_texto(t, b, ir, fundo)
    if tipo == "Faixa de destaque":
        return _faixa(t, {"destaque": {"texto": b.get("titulo"), "subtexto": b.get("subtitulo")}})
    if tipo == "Faixa de chamada":
        return _chamada(t, {"titulo": b.get("titulo"), "texto": b.get("texto"), "cta_texto": b.get("botao_texto"),
                            "cta_url": b.get("url")}, ir, b.get("imagem"))
    if tipo == "Produtos":
        colunas = 2 if str(b.get("colunas")) == "2" else 3
        return _grelha(t, ps, ir, colunas, fundo, int(b.get("maximo") or 6))
    if tipo == "Produto em destaque":
        return _destaque_produto(t, ps[0] if ps else None, {"cta_texto": b.get("botao_texto"),
                                                             "rotulo": b.get("rotulo")}, ir)
    if tipo == "Vantagens em colunas":
        return _itens_colunas(t, c.get("itens"), ir, fundo)
    if tipo == "Números":
        return _numeros(t, c.get("itens"), fundo)
    if tipo == "Lista de artigos":
        return _lista_artigos(t, c.get("itens"), ir)
    if tipo == "Evento":
        return _evento(t, c)
    if tipo == "Testemunho":
        return _testemunho(t, b)
    if tipo == "Galeria":
        return _galeria(t, [b.get("imagem"), b.get("imagem_2"), b.get("imagem_3")], ir, b.get("url"), b.get("alt") or "")
    if tipo == "Código HTML":
        # F4 (04-12-2026, D7): só a equipa Stratechna o escreve (a campanha recusa a outros); limpo à mesma
        from orbit.marketing import rico
        h = rico.codigo(b.get("codigo"))
        return _sec(_col(f'<mj-text padding="0">{h}</mj-text>'), fundo, f"16px {LATERAL}px") if h.strip() else ""
    if tipo == "Cupão":
        return _cupao(t, b)
    if tipo == "Assinatura":
        return _assinatura(t, {"assinatura": b.get("texto")})
    if tipo == "Separador":
        return _separador(t).replace('background-color="#ffffff"', f'background-color="{fundo}"')
    if tipo == "Espaço":
        return _espaco()
    return ""


def blocos_do_modelo(chave: str, c: dict) -> list:
    """A sequência de um modelo como lista de blocos, cheia com o conteúdo que
    já existe — o desenho do modelo e o ponto de partida do editor."""
    ps = c.get("produtos") or []
    tit = {"tipo": "Título", "rotulo": c.get("rotulo"), "titulo": c.get("titulo"), "subtitulo": c.get("subtitulo")}
    txt = {"tipo": "Texto", "texto": "\n\n".join(c.get("paragrafos") or [])}
    bot = {"tipo": "Botão", "botao_texto": c.get("cta_texto"), "url": c.get("cta_url")}
    heroi = {"tipo": "Imagem com título", "rotulo": c.get("rotulo"), "imagem": c.get("imagem_topo"),
             "titulo": c.get("titulo"), "subtitulo": c.get("subtitulo"),
             "botao_texto": c.get("cta_texto"), "url": c.get("cta_url")}
    foto = {"tipo": "Imagem", "imagem": c.get("imagem_topo")}
    centro = {"alinhar": "Centro"}
    suave = {"fundo": "Suave"}
    destaque = c.get("destaque") or {}
    faixa = {"tipo": "Faixa de destaque", "titulo": destaque.get("texto"), "subtitulo": destaque.get("subtexto")}
    tem_foto = bool(_url(c.get("imagem_topo")))
    seq = {
        "newsletter": ([foto] if tem_foto else []) + [tit, txt, {"tipo": "Lista de artigos"}, {**bot, **centro}],
        "novidades": [{**tit, **centro}, {**txt, **centro}, {"tipo": "Produtos"}, {**bot, **centro}],
        "promocao": [faixa] + ([foto] if tem_foto else []) + [{**tit, **centro}, {**txt, **centro},
                                                             {"tipo": "Produtos"}, {**bot, **centro, "cor_botao": "Destaque"}],
        "produto": [{"tipo": "Produto em destaque", "botao_texto": c.get("cta_texto")}, tit, txt]
                   + ([{"tipo": "Produtos", "maximo": 3}] if len(ps) > 1 else []) + [bot],
        "catalogo": [{**tit, **centro}, {"tipo": "Produtos", "colunas": "2"}, {**bot, **centro}],
        "sazonal": [heroi, {**txt, **centro}] + ([{"tipo": "Produtos", "maximo": 3}] if ps else []),
        "evento": ([foto] if tem_foto else []) + [{**tit, **centro}, {"tipo": "Evento"}, txt,
                                                 {**bot, **centro, "cor_botao": "Destaque"}],
        "institucional": [tit, txt, {"tipo": "Assinatura", "texto": c.get("assinatura")}],
        "servicos": ([foto] if tem_foto else []) + [{**tit, **centro}, {"tipo": "Vantagens em colunas", **suave},
                                                   {"tipo": "Faixa de chamada", "titulo": c.get("cta_titulo") or "Vamos falar?",
                                                    "texto": c.get("cta_frase"), "botao_texto": c.get("cta_texto"),
                                                    "url": c.get("cta_url")}],
        "artigos": [tit, txt, {"tipo": "Lista de artigos"}],
        "boas_vindas": [heroi if tem_foto else {**tit, **centro}, {**txt, **centro},
                        {"tipo": "Vantagens em colunas", **suave}, {**bot, **centro}],
    }.get(chave) or _blocos_novos(chave, c, locals()) or [tit, txt] + ([{"tipo": "Produtos", "maximo": 3}] if ps else []) + [bot]
    return [{k: v for k, v in b.items() if v not in (None, "")} for b in seq]


def _blocos_novos(chave: str, c: dict, v: dict) -> list:
    """As sequências dos modelos de 04-12-2026. `c["_extra"]` traz o que é só do bloco (o segundo texto, o testemunho,
    o cupão…): vem do texto de partida do modelo e, numa campanha, já está nos blocos — sem ele o bloco não aparece."""
    x = c.get("_extra") or {}
    tit, txt, bot, heroi, faixa = v["tit"], v["txt"], v["bot"], v["heroi"], v["faixa"]
    centro, suave = v["centro"], v["suave"]
    heroi = heroi if v["tem_foto"] else {**tit, **centro}
    # os produtos vêm depois (montra da campanha ou loja): o bloco fica sempre, e sem produtos não aparece no email
    prods = lambda n, **k: [{"tipo": "Produtos", "maximo": n, **k}]   # noqa: E731
    um = [{"tipo": "Produto em destaque", "botao_texto": c.get("cta_texto")}]
    texto2 = [{"tipo": "Texto", "texto": x["texto_2"], **suave, **centro}] if x.get("texto_2") else []
    assin = [{"tipo": "Assinatura", "texto": c.get("assinatura")}] if c.get("assinatura") else []
    redes = [{"tipo": "Redes sociais"}]
    test = x.get("testemunho") or {}
    testemunho = [{"tipo": "Testemunho", "texto": test.get("texto"), "titulo": test.get("titulo"),
                   "subtitulo": test.get("subtitulo")}] if test.get("texto") else []
    cup = x.get("cupao") or {}
    cupao = [{"tipo": "Cupão", "titulo": cup.get("titulo"), "texto": cup.get("texto"),
              "subtitulo": cup.get("subtitulo")}] if cup.get("titulo") else []
    ch = x.get("chamada") or {}
    chamada = [{"tipo": "Faixa de chamada", "titulo": ch.get("titulo"), "texto": ch.get("texto"),
                "botao_texto": ch.get("botao_texto") or c.get("cta_texto"), "url": c.get("cta_url")}] if ch.get("titulo") else []
    lados = [{"tipo": "Imagem e texto", "rotulo": it.get("rotulo"), "titulo": it.get("titulo"), "texto": it.get("texto"),
              "imagem": it.get("imagem"), "posicao": "Imagem à direita" if n % 2 else None}
             for n, it in enumerate(x.get("lados") or [])]
    return {
        "boas_festas": [heroi, {**txt, **centro}] + prods(3) + texto2 + assin + redes,
        "natal": [heroi, {**txt, **centro}] + prods(4, colunas="2") + cupao + chamada + assin,
        "ano_novo": [heroi, txt, {"tipo": "Números"}] + texto2 + [{**bot, **centro}] + assin + redes,
        "pascoa": [heroi, {**txt, **centro}] + prods(3) + texto2 + assin,
        "black_friday": [faixa, heroi] + um + prods(6) + cupao + [{"tipo": "Vantagens em colunas", **suave}] + chamada,
        "lancamento": [heroi, {"tipo": "Vantagens em colunas"}] + um + chamada,
        "o_que_ha_de_novo": [heroi, txt] + lados + texto2 + [{**bot, **centro}],
        "caso": [heroi, {"tipo": "Números"}] + lados + testemunho + chamada,
        "dicas": [tit, txt] + ([faixa] if faixa.get("titulo") else []) + lados + chamada,
        "evento_resumo": [{**tit, **centro}, {**txt, **centro}]
                         + ([{"tipo": "Galeria", "imagem": x["galeria"][0], "imagem_2": x["galeria"][1],
                              "imagem_3": x["galeria"][2]}] if len(x.get("galeria") or []) >= 3 else [])
                         + [{"tipo": "Números"}] + testemunho
                         + ([{"tipo": "Evento"}] if (c.get("evento") or {}).get("data") else []) + [{**bot, **centro}],
        "reativacao": [{**tit, **centro}, {**txt, **centro}, {"tipo": "Vantagens em colunas", **suave}] + prods(3)
                      + cupao + [{**bot, **centro}],
        "avaliacao": [{**tit, **centro}, {**txt, **centro}, {**bot, **centro}] + testemunho + assin,
    }.get(chave) or []


def gerar(conteudo: dict, ident: dict, *, ir: Callable[[str], str], remover: str, motivo: str,
          legal_texto: str, pixel: Optional[str] = None, assunto: str = "",
          pre_cabecalho: str = "", img: Optional[Callable] = None, edicao: bool = False) -> str:
    """O HTML final da mensagem. `ir` transforma cada endereço no que é medido;
    `img(url, largura, altura)` devolve o endereço da imagem recortada à medida."""
    from mjml import mjml2html
    t = _Tema(ident, img)
    _IR.set(ir)
    css_elementos = []
    marca_css = _CSS_ELEMENTOS.set(css_elementos)
    if conteudo.get("blocos"):
        # 15-12-2026: nos títulos, um Enter é quebra de linha escolhida por quem escreve (vira <br> no fim)
        conteudo = {**conteudo, "blocos": [_quebras(b) for b in conteudo["blocos"]]}
    if edicao and conteudo.get("blocos"):
        conteudo = {**conteudo, "blocos": [_marcar_campos(i, b) for i, b in enumerate(conteudo["blocos"])]}
    chave = conteudo.get("modelo") if conteudo.get("modelo") in MODELOS else "relacao"
    fontes = "".join(
        f'<mj-font name="{_e(f)}" href="https://fonts.googleapis.com/css2?family={_e(f).replace(" ", "+")}:wght@400;700;800&amp;display=swap" />'
        for f in {x for x in (t.fonte_titulos, t.fonte_texto) if x})
    rastos = f'<mj-raw><img src="{_e(pixel)}" width="1" height="1" alt="" style="display:block;border:0" /></mj-raw>' if pixel else ""
    corpo = (_desenhar(t, conteudo["blocos"], conteudo, ir, edicao) if conteudo.get("blocos")
             else _corpo(chave, t, conteudo, ir))
    blocos = conteudo.get("blocos") or []
    i_cab = next((i for i, b in enumerate(blocos) if b.get("tipo") == "Cabeçalho"), None)
    i_rod = next((i for i, b in enumerate(blocos) if b.get("tipo") == "Rodapé"), None)
    b_cab = blocos[i_cab] if i_cab is not None else None
    b_rod = blocos[i_rod] if i_rod is not None else None
    cab = _cabecalho(_com_cor(t, _cor_livre(b_cab), "Cabeçalho"), ident, b_cab, ir)
    rod = _rodape(_com_cor(t, _cor_livre(b_rod), "Rodapé"), ident, motivo, remover, legal_texto, b_rod)
    if edicao:
        cab = _marcar(cab, "ob-cab" + (f" ob ob-{i_cab}" if i_cab is not None else ""))
        rod = _marcar(rod, "ob-rod" + (f" ob ob-{i_rod}" if i_rod is not None else ""))
    # esconder no telemóvel / no computador; na tela do editor ficam só esbatidos, para se poderem escolher
    if edicao:
        esconder = ('.ob-esc-pc {{ opacity:.4 }} @media (max-width:480px) {{ .ob-esc-pc {{ opacity:1 }} '
                    '.ob-esc-tel {{ opacity:.4 }} }}')
    else:
        esconder = ('.ob-esc-pc {{ display:none !important; mso-hide:all; max-height:0; overflow:hidden }} '
                    '@media (max-width:480px) {{ .ob-esc-tel {{ display:none !important }} '
                    '.ob-esc-pc {{ display:block !important; max-height:none !important; overflow:visible !important }} }}')
    esconder = esconder.replace("{{", "{").replace("}}", "}")
    fonte_mjml = (
        f'<mjml lang="pt"><mj-head><mj-title>{_e(assunto)}</mj-title>'
        f'<mj-preview>{_e(pre_cabecalho)}</mj-preview>{fontes}'
        f'<mj-attributes><mj-all font-family="{t.familia()}" /><mj-text color="{t.texto}" />'
        f'<mj-section text-align="left" /></mj-attributes>'
        f'<mj-style>a {{ color: {t.acento}; }} '
        f'@media (max-width:480px) {{ .mj-column-per-50, .mj-column-per-33-333, .mj-column-per-38, .mj-column-per-62 '
        f'{{ width:100% !important; max-width:100% !important; }} }} {esconder}</mj-style>'
        f'</mj-head><mj-body background-color="{t.fundo_pagina}" width="{LARGURA}px">'
        f'<mj-wrapper padding="28px 0 0" background-color="{t.fundo_pagina}">'
        # 14-12-2026: no editor de blocos o espaço antes do rodapé é o do último bloco («Espaço» ou «Avançado»); a faixa
        # branca de 12 px aparecia como um intervalo sem dono entre o último bloco e o rodapé
        + cab + corpo + ("" if conteudo.get("blocos") else _espaco(12)) + rod
        + f'</mj-wrapper>{rastos}</mj-body></mjml>')
    _CSS_ELEMENTOS.reset(marca_css)
    resultado = mjml2html(fonte_mjml)
    h = resultado if isinstance(resultado, str) else getattr(resultado, "html", str(resultado))
    if css_elementos:
        # marcas que tenham ido parar a um atributo (alt, title…) saem sem estilo; as do texto viram <span style>
        h = re.sub(r"<[^>]*>", lambda m: re.sub(f"[{_EST_INI}{_EST_FIM}]|{_EST_INI}?[0-9]+{_EST_MEIO}", "", m.group(0))
                   if _EST_MEIO in m.group(0) or _EST_FIM in m.group(0) else m.group(0), h)
        h = re.sub(_EST_INI + "([0-9]+)" + _EST_MEIO,
                   lambda m: f'<span style="{html.escape(css_elementos[int(m.group(1))], quote=True)}">', h)
        h = h.replace(_EST_FIM, "</span>")
    if _QUEBRA in h:   # dentro de uma etiqueta (alt, title) a quebra é um espaço; no texto é <br>
        h = re.sub(r"<[^>]*>", lambda m: m.group(0).replace(_QUEBRA, " "), h).replace(_QUEBRA, "<br>")
    h = _medidas_imagens(h, medir=not edicao)
    if edicao:
        h = _desmarcar(h)
    # um texto marcado que tenha ido parar a um atributo (nunca devia) não pode deixar as marcas no HTML
    return h.replace(_INI, "").replace(_MEIO, "").replace(_FIM, "").replace(_EST_INI, "").replace(_EST_MEIO, "").replace(_EST_FIM, "").replace(_QUEBRA, " ")


# 16-12-2026: o Frappe passa o HTML pelo premailer antes de o pôr na fila, e o premailer copia o «width:100%» do
# estilo da imagem para o atributo — o logótipo da Arnox (1451 px) saiu com width="100%" dentro de uma célula de 90 px.
# Ao reencaminhar ou responder, o Outlook deita fora a célula e a imagem fica no tamanho original. Por isso a largura
# vai em píxeis no estilo (com max-width:100% para o telemóvel) e, nas imagens pequenas, também a altura.
PEQUENA = 240


def _medidas_imagens(h: str, medir: bool = True) -> str:
    def medidas(url):
        if not medir:
            return None
        try:
            from orbit.marketing import imagens
            return imagens.dimensoes(html.unescape(url))
        except Exception:  # noqa: BLE001 — fora do Frappe (ensaios) ou sem rede: só a largura
            return None

    def uma(m):
        tag = m.group(0)
        w = re.search(r'\swidth="(\d+)"', tag)
        if not w or 'style="' not in tag:
            return tag
        largura = int(w.group(1))
        if largura <= 1:
            return tag
        altura = None
        if largura <= PEQUENA:
            src = re.search(r'\ssrc="([^"]+)"', tag)
            dim = medidas(src.group(1)) if src else None
            if dim and dim[0] > 0:
                altura = max(1, round(largura * dim[1] / dim[0]))

        def estilo(e):
            css = e.group(1)
            css = re.sub(r"(^|;)\s*width\s*:\s*100%\s*", rf"\1width:{largura}px;max-width:100%", css)
            if altura:
                css = re.sub(r"(^|;)\s*height\s*:\s*auto\s*", rf"\1height:{altura}px", css)
            return f'style="{css}"'
        tag = re.sub(r'style="([^"]*)"', estilo, tag, count=1)
        if altura:
            tag = re.sub(r'\sheight="auto"', f' height="{altura}"', tag, count=1)
        return tag
    return re.sub(r"<img\b[^>]*>", uma, h)


def ligacoes(conteudo: dict) -> list:
    """Todos os endereços para onde a mensagem leva, por ordem fixa."""
    urls = [conteudo.get("cta_url")]
    urls += [p.get("url") for p in conteudo.get("produtos") or []]
    urls += [i.get("url") for i in conteudo.get("itens") or []]
    # Os blocos no fim: as posições acima não mudam, e um clique registado
    # numa campanha antiga continua a apontar para o mesmo sítio.
    urls += [b.get("url") for b in conteudo.get("blocos") or []]
    # F2 (04-12-2026): a segunda ligação (Duas colunas, Dois botões) e as do cabeçalho — também no fim
    urls += [b.get("url_2") for b in conteudo.get("blocos") or []]
    urls += [u for b in conteudo.get("blocos") or [] if b.get("tipo") == "Cabeçalho"
             for _r, u in _ligacoes_do_cabecalho(b.get("ligacoes"))]
    # F3 (04-12-2026): as ligações escritas dentro dos textos — também no fim
    from orbit.marketing import rico
    urls += [u for b in conteudo.get("blocos") or [] for campo in ("texto", "texto_2") for u in rico.ligacoes(b.get(campo))]
    urls += [u for p in conteudo.get("paragrafos") or [] for u in rico.ligacoes(p)]
    # F1b: os produtos que cada bloco foi buscar à loja (fixados ao aprovar e antes de sair, por isso as
    # posições não mudam entre o envio e o clique). Sempre no fim, pela mesma razão dos blocos.
    urls += [p.get("url") for b in conteudo.get("blocos") or [] for p in b.get("_produtos") or []]
    saida = []
    for u in urls:
        u = _url(u)
        if u and u not in saida:
            saida.append(u)
    return saida


_PX = "https://images.pexels.com/photos/{0}/pexels-photo-{0}.jpeg"
FOTOS_EXEMPLO = {
    "topo": _PX.format(4884116), "promocao": _PX.format(7987752), "sazonal": _PX.format(6334749),
    "evento": _PX.format(9275222), "equipa": _PX.format(8190827), "retrato": _PX.format(16160809),
    "artigos": [_PX.format(7693692), _PX.format(326514), _PX.format(204511)],
    "produtos": [_PX.format(3394653), _PX.format(6157408), _PX.format(12269763),
                 _PX.format(31785816), _PX.format(9058883), _PX.format(1464625)],
}


FOTOS_EXEMPLO.update({
    "boas_festas": _PX.format(35163663), "natal": _PX.format(10347587), "ano_novo": _PX.format(5716525),
    "pascoa": _PX.format(4022593), "black_friday": _PX.format(7987586), "lancamento": _PX.format(3394653),
    "o_que_ha_de_novo": _PX.format(4238498), "caso": _PX.format(7495291), "evento_resumo": _PX.format(26202153),
    "reativacao": _PX.format(30727752), "avaliacao": _PX.format(7190924), "dicas": _PX.format(34601),
})

# O texto de partida dos modelos de 04-12-2026: entra na campanha ao escolher o modelo, para se editar. O que está entre
# [ ] é para completar (a verificação antes da aprovação avisa se ficar). Sem endereços: cada um põe os seus.
INICIOS = {
    "boas_festas": {
        "assunto": "Boas Festas da nossa equipa", "pre": "Um obrigado por este ano e o nosso horário nas festas.",
        "rotulo": "Boas Festas", "titulo": "Obrigado por este ano", "subtitulo": "Votos de um Natal feliz e de um bom Ano Novo",
        "paragrafos": ["{{nome|Olá}}, foi um ano cheio, e foi bom fazê-lo consigo.",
                       "Desejamos-lhe umas festas tranquilas, perto de quem mais gosta."],
        "texto_2": "Nas festas: [dias e horário]. Encomendas feitas até [data] chegam antes do Natal.",
        "assinatura": "Com os melhores votos,\nA equipa"},
    "natal": {
        "assunto": "Ideias de oferta para este Natal", "pre": "Escolhas da nossa equipa e os prazos para chegar a tempo.",
        "rotulo": "Natal", "titulo": "Ofertas que ficam na memória", "subtitulo": "As escolhas da nossa equipa para este Natal",
        "paragrafos": ["{{nome|Olá}}, juntámos algumas ideias para quem ainda procura a oferta certa.",
                       "Todas seguem embrulhadas, prontas a oferecer."],
        "cta_texto": "Ver as sugestões",
        "cupao": {"titulo": "[CÓDIGO]", "texto": "[desconto] em toda a loja", "subtitulo": "Válido até [data]"},
        "chamada": {"titulo": "Chega a tempo do Natal", "texto": "Encomendas feitas até [data] são entregues antes de dia 24.",
                    "botao_texto": "Encomendar"},
        "assinatura": "Boas Festas,\nA equipa"},
    "ano_novo": {
        "assunto": "O nosso ano em números (e o que vem aí)", "pre": "Obrigado por fazer parte dele.",
        "rotulo": "Feliz Ano Novo", "titulo": "Um ano para recordar", "subtitulo": "Obrigado por fazer parte dele",
        "paragrafos": ["{{nome|Olá}}, antes de começar o ano novo, olhamos para trás com gratidão.",
                       "Foi um ano de trabalho, de aprendizagem e de muitas pessoas novas à nossa volta."],
        "itens": [{"titulo": "[número]", "texto": "clientes acompanhados"}, {"titulo": "[número]", "texto": "projetos entregues"},
                  {"titulo": "[número]", "texto": "novidades lançadas"}],
        "texto_2": "Para o ano que vem: [o que vem aí — um serviço, uma loja, uma mudança].",
        "cta_texto": "Saber mais",
        "assinatura": "Feliz Ano Novo,\nA equipa"},
    "pascoa": {
        "assunto": "Votos de uma Páscoa feliz", "pre": "Algumas sugestões e o nosso horário nesta semana.",
        "rotulo": "Páscoa", "titulo": "Uma Páscoa feliz", "subtitulo": "Com votos de dias de descanso e boa companhia",
        "paragrafos": ["{{nome|Olá}}, a primavera chegou e com ela a Páscoa.",
                       "Desejamos-lhe uns dias tranquilos, em família."],
        "texto_2": "Na semana da Páscoa: [dias e horário].",
        "assinatura": "Boa Páscoa,\nA equipa"},
    "black_friday": {
        "assunto": "Black Friday: [desconto] até [dia]", "pre": "Os preços mais baixos do ano, só por poucos dias.",
        "destaque": {"texto": "[−30%]", "subtexto": "Em toda a loja, até [dia]"},
        "rotulo": "Black Friday", "titulo": "Os preços mais baixos do ano", "subtitulo": "Só até [dia], enquanto houver stock",
        "paragrafos": ["{{nome|Olá}}, chegou a semana que muitos esperam."],
        "cta_texto": "Ver as ofertas",
        "itens": [{"titulo": "Envio rápido", "texto": "Expedimos em [prazo]."},
                  {"titulo": "Garantia", "texto": "Todos os artigos com garantia."},
                  {"titulo": "Apoio próximo", "texto": "Respondemos a todas as dúvidas."}],
        "cupao": {"titulo": "[CÓDIGO]", "texto": "Mais [desconto] na primeira compra", "subtitulo": "Válido até [dia]"},
        "chamada": {"titulo": "Acaba [dia]", "texto": "Depois disso os preços voltam ao normal.", "botao_texto": "Aproveitar"}},
    "lancamento": {
        "assunto": "Apresentamos [nome do produto]", "pre": "Uma novidade pensada para [para quem].",
        "rotulo": "Novidade", "titulo": "[Nome do produto ou serviço]", "subtitulo": "[O que resolve, numa frase]",
        "cta_texto": "Conhecer",
        "itens": [{"titulo": "[Vantagem 1]", "texto": "Uma frase que explica a vantagem."},
                  {"titulo": "[Vantagem 2]", "texto": "Uma frase que explica a vantagem."},
                  {"titulo": "[Vantagem 3]", "texto": "Uma frase que explica a vantagem."}],
        "chamada": {"titulo": "Seja dos primeiros", "texto": "[Condição de lançamento, se houver].", "botao_texto": "Conhecer"}},
    "o_que_ha_de_novo": {
        "assunto": "O que há de novo em [produto ou serviço]", "pre": "As melhorias deste mês, em poucas linhas.",
        "rotulo": "O que há de novo", "titulo": "Melhorámos [o quê]", "subtitulo": "O que muda para si",
        "paragrafos": ["{{nome|Olá}}, ouvimos o que nos disse e pusemos mãos à obra."],
        "lados": [{"titulo": "[Novidade principal]", "texto": "O que é, para que serve e como se usa."},
                  {"titulo": "[Segunda novidade]", "texto": "O que é, para que serve e como se usa."}],
        "texto_2": "E ainda: [pequenas melhorias, uma por linha].",
        "cta_texto": "Experimentar"},
    "caso": {
        "assunto": "Como a [cliente] conseguiu [resultado]", "pre": "Um caso real, contado por quem o viveu.",
        "rotulo": "Caso de cliente", "titulo": "Como a [cliente] conseguiu [resultado]", "subtitulo": "[Setor] · [onde]",
        "itens": [{"titulo": "[+00%]", "texto": "[o que subiu]"}, {"titulo": "[00]", "texto": "[o que se poupou]"},
                  {"titulo": "[0 meses]", "texto": "até ao resultado"}],
        "lados": [{"rotulo": "O desafio", "titulo": "[O problema que tinham]", "texto": "Duas ou três frases sobre o ponto de partida."},
                  {"rotulo": "A solução", "titulo": "[O que fizemos]", "texto": "Duas ou três frases sobre o caminho."}],
        "testemunho": {"texto": "[A frase da cliente, com autorização.]", "titulo": "[Nome]", "subtitulo": "[Cargo, empresa]"},
        "cta_texto": "Pedir proposta",
        "chamada": {"titulo": "Quer um resultado assim?", "texto": "Falamos sobre o seu caso, sem compromisso.",
                    "botao_texto": "Pedir proposta"}},
    "dicas": {
        "assunto": "[Número] dicas para [objetivo]", "pre": "Cinco minutos de leitura que poupam horas.",
        "rotulo": "Dicas e guias", "titulo": "[Número] dicas para [objetivo]", "subtitulo": "Cinco minutos de leitura",
        "paragrafos": ["{{nome|Olá}}, hoje partilhamos o que aprendemos com [experiência].",
                       "1. [Primeira dica]\n2. [Segunda dica]\n3. [Terceira dica]"],
        "destaque": {"texto": "[A ideia principal]", "subtexto": "Se guardar só uma coisa, guarde esta."},
        "lados": [{"rotulo": "Na prática", "titulo": "[Um exemplo]", "texto": "Como ficou num caso real."}],
        "cta_texto": "Ler o guia completo",
        "chamada": {"titulo": "Precisa de ajuda com isto?", "texto": "Fazemos por si, do princípio ao fim.",
                    "botao_texto": "Falar connosco"}},
    "evento_resumo": {
        "assunto": "Obrigado por ter estado connosco", "pre": "As fotografias, os números e o que vem a seguir.",
        "rotulo": "Depois do evento", "titulo": "Obrigado por ter vindo", "subtitulo": "[Nome do evento] · [data]",
        "paragrafos": ["{{nome|Olá}}, foi bom vê-lo. Aqui fica um resumo do que se passou."],
        "itens": [{"titulo": "[000]", "texto": "participantes"}, {"titulo": "[00]", "texto": "oradores"},
                  {"titulo": "[0 h]", "texto": "de conversa"}],
        "testemunho": {"texto": "[O que disse um participante.]", "titulo": "[Nome]", "subtitulo": "[Empresa]"},
        "cta_texto": "Ver as fotografias"},
    "reativacao": {
        "assunto": "{{nome|Olá}}, temos saudades suas", "pre": "Muita coisa mudou desde a última vez.",
        "rotulo": "Há quanto tempo", "titulo": "Temos saudades suas", "subtitulo": "Muita coisa mudou desde a última visita",
        "paragrafos": ["{{nome|Olá}}, já há algum tempo que não nos vemos.",
                       "Entretanto mudámos algumas coisas, e achamos que vai gostar."],
        "itens": [{"titulo": "[Novidade 1]", "texto": "Uma frase sobre o que mudou."},
                  {"titulo": "[Novidade 2]", "texto": "Uma frase sobre o que mudou."},
                  {"titulo": "[Novidade 3]", "texto": "Uma frase sobre o que mudou."}],
        "cupao": {"titulo": "[CÓDIGO]", "texto": "[Desconto] para voltar", "subtitulo": "Válido até [data]"},
        "cta_texto": "Ver as novidades"},
    "avaliacao": {
        "assunto": "Como correu, {{nome|}}?", "pre": "Um minuto da sua opinião ajuda quem vem a seguir.",
        "rotulo": "A sua opinião", "titulo": "Como correu?", "subtitulo": "Um minuto da sua opinião",
        "paragrafos": ["{{nome|Olá}}, esperamos que esteja a gostar.",
                       "A sua opinião ajuda outras pessoas a escolher, e ajuda-nos a fazer melhor."],
        "cta_texto": "Deixar a minha opinião",
        "testemunho": {"texto": "[Uma opinião de outro cliente, com autorização.]", "titulo": "[Nome]"},
        "assinatura": "Obrigado,\nA equipa"},
}
_EXTRA = ("texto_2", "cupao", "chamada", "testemunho", "lados", "galeria")
_EXEMPLOS_PREENCHIDOS = {"[desconto]": "20%", "[CÓDIGO]": "FESTAS20", "[data]": "18 de Dezembro", "[dia]": "domingo",
                         "[−30%]": "−30%", "[número]": "1 240", "[prazo]": "24 horas", "[dias e horário]":
                         "de 24 a 26 de Dezembro estamos fechados; nos restantes dias, das 9h às 18h"}


def _preencher_exemplo(v):
    """Para a galeria: os [ ] com um valor de exemplo (ou sem os parênteses)."""
    if isinstance(v, str):
        for a, b in _EXEMPLOS_PREENCHIDOS.items():
            v = v.replace(a, b)
        return re.sub(r"\[([^\]]{1,60})\]", r"\1", v)
    if isinstance(v, list):
        return [_preencher_exemplo(x) for x in v]
    if isinstance(v, dict):
        return {k: _preencher_exemplo(x) for k, x in v.items()}
    return v


def _conteudo_inicio(chave: str) -> dict:
    i = INICIOS[chave]
    return {"modelo": chave, "rotulo": i.get("rotulo"), "titulo": i.get("titulo"), "subtitulo": i.get("subtitulo"),
            "paragrafos": list(i.get("paragrafos") or []), "cta_texto": i.get("cta_texto"), "cta_url": None,
            "imagem_topo": FOTOS_EXEMPLO.get(chave), "destaque": dict(i.get("destaque") or {}),
            "evento": {}, "assinatura": i.get("assinatura"), "produtos": [],
            "itens": [dict(x) for x in i.get("itens") or []], "_extra": {k: i[k] for k in _EXTRA if k in i}}


def inicio(chave: str) -> dict | None:
    """Os campos da campanha com o texto de partida de um modelo (só os de 04-12-2026; os outros começam vazios) —
    a galeria «Usar numa campanha» e a ponte põem-nos na campanha nova, com os blocos já montados."""
    if chave not in INICIOS:
        return None
    i, c = INICIOS[chave], _conteudo_inicio(chave)
    d = c.get("destaque") or {}
    return {"modelo": MODELOS[chave]["nome"], "titulo": MODELOS[chave]["nome"], "linha_assunto": i.get("assunto"),
            "pre_cabecalho": i.get("pre"), "rotulo": c["rotulo"], "titulo_email": c["titulo"], "subtitulo": c["subtitulo"],
            "texto": "\n\n".join(c["paragrafos"]), "cta_texto": c["cta_texto"], "imagem_topo": c["imagem_topo"],
            "destaque_texto": d.get("texto"), "destaque_subtexto": d.get("subtexto"), "assinatura": c["assinatura"],
            "itens": [{"titulo": x.get("titulo"), "texto": x.get("texto")} for x in c["itens"]],
            "blocos": blocos_do_modelo(chave, c)}


def exemplo(chave: str) -> dict:
    """Conteúdo de exemplo para mostrar um modelo antes de haver texto — com
    fotografias reais, para se ver o desenho como vai ficar."""
    nomes = ["Auscultadores sem fios", "Relógio clássico", "Cadeira ergonómica", "Caneca de cerâmica",
             "Auscultadores estúdio", "Conjunto desportivo"]
    produtos = [{"nome": nomes[n], "preco": f"{49 + n * 30},90 €", "url": "https://exemplo.pt/p",
                 "descricao": "Uma frase curta que diz porque vale a pena.", "imagem": FOTOS_EXEMPLO["produtos"][n],
                 **({"preco_antigo": f"{69 + n * 30},90 €", "etiqueta": "−25%"} if chave == "promocao" else {}),
                 **({"etiqueta": "Novo"} if chave == "novidades" and n == 0 else {})} for n in range(6)]
    artigos = [{"titulo": t, "texto": "Um resumo de duas linhas que leva a ler o artigo completo no site.",
                "url": "https://exemplo.pt/blog", "imagem": FOTOS_EXEMPLO["artigos"][n]}
               for n, t in enumerate(("Cinco tendências para este trimestre", "Como renovámos o nosso site",
                                      "O guia rápido para começar"))]
    vantagens = [{"titulo": t, "texto": "Uma frase que explica a vantagem para quem compra.", "url": "https://exemplo.pt/s"}
                 for t in ("Rapidez", "Qualidade", "Apoio próximo")]
    foto = {"newsletter": FOTOS_EXEMPLO["topo"], "promocao": FOTOS_EXEMPLO["promocao"],
            "sazonal": FOTOS_EXEMPLO["sazonal"], "evento": FOTOS_EXEMPLO["evento"],
            "servicos": FOTOS_EXEMPLO["equipa"], "boas_vindas": FOTOS_EXEMPLO["equipa"]}.get(chave)
    rotulo = {"newsletter": "Newsletter de Outubro", "novidades": "Acabou de chegar", "promocao": "Só esta semana",
              "sazonal": "Especial de Natal", "evento": "Convite", "servicos": "O que fazemos",
              "boas_vindas": "Bem-vindo", "catalogo": "Catálogo", "artigos": "Do nosso blog"}.get(chave)
    if chave in INICIOS:
        c = _preencher_exemplo(_conteudo_inicio(chave))
        x = c["_extra"]
        for n, lado in enumerate(x.get("lados") or []):
            lado.setdefault("imagem", (FOTOS_EXEMPLO["artigos"] + [FOTOS_EXEMPLO["equipa"]])[n % 4])
        if chave == "evento_resumo":
            x["galeria"] = FOTOS_EXEMPLO["artigos"]
            c["evento"] = {"data": "15 de Março", "hora": "18h30", "local": "Lisboa"}
        if chave in ("boas_festas", "natal", "pascoa", "black_friday", "lancamento", "reativacao"):
            c["produtos"] = produtos
        return {**c, "cta_url": "https://exemplo.pt"}
    return {"modelo": chave, "rotulo": rotulo, "titulo": MODELOS[chave]["nome"] if chave != "boas_vindas" else "Que bom tê-lo connosco",
            "subtitulo": MODELOS[chave]["para"].capitalize(), "imagem_topo": foto,
            "paragrafos": ["{{nome}}, este é um texto de exemplo para mostrar como fica o modelo com a sua marca.",
                           "Na campanha a sério, este texto é escrito para a ocasião, com o tom da sua empresa."],
            "cta_texto": "Ver mais", "cta_url": "https://exemplo.pt", "produtos": produtos,
            "itens": artigos if chave in ("newsletter", "artigos") else vantagens,
            "destaque": {"texto": "−25%", "subtexto": "Em toda a loja, até domingo"},
            "evento": {"data": "15 de Novembro", "hora": "18h30", "local": "Lisboa"},
            "assinatura": "Com os melhores cumprimentos,\nA equipa"}


# Os nomes que o utilizador escolhe no Orbit → as chaves dos modelos.
POR_NOME = {m["nome"]: k for k, m in MODELOS.items()}
POR_NOME.update({"Comunicado": "institucional"})
