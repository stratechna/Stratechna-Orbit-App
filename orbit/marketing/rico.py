"""Texto com formatação mínima nos blocos dos emails (F3 do editor, 04-12-2026; docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md).

D5 = a: só negrito, itálico e ligação. Escreve-se no próprio email (duplo clique na tela do editor) e guarda-se nos
campos de texto do bloco como HTML mínimo; tudo o resto é texto. Este saneador é a única porta: o desenhador passa
SEMPRE por ele, por isso o que quer que chegue ao campo (formulário do desk, ponte do portal, IA) sai limpo — nunca
script, estilo, iframe, formulário, atributos ou ligações que não sejam http(s).
"""

import html
import re
from html.parser import HTMLParser
from typing import Callable, Optional

_SINONIMOS = {"strong": "b", "em": "i"}
_SALTAR = {"script", "style", "iframe", "object", "embed", "form", "input", "textarea", "select", "button", "svg",
           "math", "template", "noscript", "head", "title"}
_BLOCOS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "blockquote"}


class _Limpo(HTMLParser):
    def __init__(self, ir: Optional[Callable[[str], str]], cor: Optional[str]):
        super().__init__(convert_charrefs=True)
        self.ir, self.cor = ir, cor
        self.saida, self.abertas, self.saltar = [], [], 0

    def handle_starttag(self, tag, attrs):
        tag = _SINONIMOS.get(tag, tag)
        if tag in _SALTAR:
            self.saltar += 1
            return
        if self.saltar:
            return
        if tag == "br":
            self.saida.append("\n")
        elif tag in ("b", "i"):
            self.saida.append(f"<{tag}>")
            self.abertas.append(tag)
        elif tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            if re.match(r"^https?://", href, re.I):
                destino = self.ir(href) if self.ir else href
                estilo = f' style="color:{self.cor};text-decoration:underline"' if self.cor else ""
                self.saida.append(f'<a href="{html.escape(destino, quote=True)}"{estilo}>')
                self.abertas.append("a")
            else:
                self.abertas.append("")          # ligação recusada: fica o texto
        elif tag in _BLOCOS and self.saida and not self.saida[-1].endswith("\n"):
            self.saida.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if _SINONIMOS.get(tag, tag) in _SALTAR:
            self.saltar -= 1

    def handle_endtag(self, tag):
        tag = _SINONIMOS.get(tag, tag)
        if tag in _SALTAR:
            self.saltar = max(0, self.saltar - 1)
            return
        if tag in ("b", "i", "a"):
            for k in range(len(self.abertas) - 1, -1, -1):
                if self.abertas[k] in (tag, "") and (tag == "a" or self.abertas[k] == tag):
                    # fecha também o que ficou aberto por cima (HTML mal fechado não passa para o email)
                    for x in reversed(self.abertas[k:]):
                        if x:
                            self.saida.append(f"</{x}>")
                    del self.abertas[k:]
                    break

    def handle_data(self, data):
        if not self.saltar:
            self.saida.append(html.escape(data, quote=False))

    def fim(self) -> str:
        self.close()
        for x in reversed(self.abertas):
            if x:
                self.saida.append(f"</{x}>")
        return "".join(self.saida)


def limpar(texto, ir: Optional[Callable[[str], str]] = None, cor: Optional[str] = None) -> str:
    """O texto com só <b>, <i> e <a href="http(s)…"> (o resto escapado); quebras de linha como \\n."""
    p = _Limpo(ir, cor)
    p.feed(str(texto or "").replace("\r\n", "\n"))
    return p.fim()


def desenhar(texto, ir: Optional[Callable[[str], str]] = None, cor: Optional[str] = None) -> str:
    """Para dentro do email: limpo e com as quebras de linha em <br>."""
    return limpar(texto, ir, cor).replace("\n", "<br>")


def ligacoes(texto) -> list:
    """Os endereços das ligações escritas no texto (para as medir)."""
    return [u for u in re.findall(r'<a\b[^>]*\bhref="(https?://[^"]+)"', limpar(texto), re.I)]


def simples(texto) -> str:
    """Sem formatação nenhuma (para o texto simples do email e para os assuntos)."""
    return html.unescape(re.sub(r"<[^>]+>", "", limpar(texto)))
