"""Adaptador Moloni (programa certificado AT n.º 1456) — C1 da DP8, 05-11-2026.

O que se sabe da API v1 vem do portal, que a usa há meses para a faturação da Stratechna
(backend/app/moloni_client.py), e foi aprendido à força:

- Pedidos POST em formulário «à PHP» (products[0][taxes][0][tax_id]=…), com `access_token` na query e
  `company_id` em todos.
- Uma inserção recusada NÃO dá erro HTTP: devolve 200 com uma LISTA de avisos de validação. Só um dict com
  `valid == 1` é sucesso.
- `customers/insert` exige `number` (o Moloni não atribui o seguinte: `"0"` grava mesmo zero), e
  `maturity_date_id`, `payment_method_id`, `delivery_method_id` reais da empresa — vêm da Ligacao.
- O `value` de uma taxa num produto é o MONTANTE, não a percentagem; a percentagem está em `tax.value`.
- `status: 0` cria um RASCUNHO (não é documento fiscal, não gasta numeração, pode apagar-se); `status: 1`
  fecha-o com o número definitivo — irreversível (só nota de crédito).
- 4xx (excepto 429) é erro dos dados: não se repete. Rede, 429 e 5xx repetem-se (a fila volta a tentar).
"""
from __future__ import annotations

import time
from typing import Optional

from orbit.faturacao.base import (CONSUMIDOR_FINAL, Adaptador, Cliente, ErroFaturacao, Linha, Pedido, Resultado,
                                  limpar_nif, registar, validar_pedido)

API = "https://api.moloni.pt/v1"
MODULO = {"fatura": "invoices", "fatura_recibo": "invoiceReceipts", "nota_credito": "creditNotes",
          "recibo": "receipts",
          # 25-11-2026: pró-forma (não fiscal) e guia de transporte (comunicada à AT pelo Moloni ao fechar)
          "proforma": "proFormaInvoices",
          # 24-12-2026 (L3): no Moloni «deliveryNotes» é a GUIA DE REMESSA e «billsOfLading» a GUIA DE TRANSPORTE
          # (moloni.pt/dev/documents/…); até aqui a guia de transporte do Orbit seguia como guia de remessa (nenhuma
          # tinha sido emitida). Fatura simplificada e nota de débito novas.
          "guia": "billsOfLading", "guia_remessa": "deliveryNotes",
          "fatura_simplificada": "simplifiedInvoices", "nota_debito": "debitNotes"}
SERIE_BASE = {"fatura_recibo": "fatura", "fatura_simplificada": "fatura", "nota_debito": "fatura", "guia_remessa": "guia"}
GUIAS = ("guia", "guia_remessa")
# country_id do Moloni por código ISO, lidos de countries/getAll a 28-12-2026. Os que cá estavam eram de outra lista
# (França dava Fiji, Itália dava Islândia…) e os que faltavam seguiam como Portugal.
PAISES = {
    "AC": 17, "AD": 7, "AE": 65, "AF": 2, "AG": 10, "AI": 9, "AL": 5, "AM": 15, "AN": 11, "AO": 8, "AR": 14, "AS": 189,
    "AT": 19, "AU": 18, "AW": 16, "AX": 254, "AZ": 20, "BA": 31, "BB": 24, "BD": 23, "BE": 25, "BF": 36, "BG": 35, "BH": 22,
    "BI": 37, "BJ": 27, "BL": 237, "BM": 28, "BN": 34, "BO": 30, "BQ": 235, "BR": 33, "BS": 21, "BT": 38, "BW": 32, "BY": 29,
    "BZ": 26, "CA": 42, "CD": 177, "CF": 175, "CG": 52, "CH": 203, "CI": 56, "CK": 53, "CL": 47, "CM": 40, "CN": 48, "CO": 50,
    "CR": 57, "CU": 59, "CV": 39, "CW": 239, "CY": 49, "CZ": 176, "DE": 6, "DJ": 60, "DK": 61, "DM": 62, "DO": 178, "DZ": 13,
    "EC": 66, "EE": 72, "EG": 64, "ER": 67, "ES": 70, "ET": 73, "FI": 77, "FJ": 75, "FK": 133, "FM": 141, "FO": 74, "FR": 79,
    "GA": 80, "GB": 174, "GD": 85, "GE": 83, "GF": 92, "GG": 240, "GH": 82, "GI": 84, "GL": 87, "GM": 81, "GN": 94, "GP": 88,
    "GQ": 95, "GR": 86, "GT": 90, "GU": 89, "GW": 93, "GY": 91, "HK": 100, "HN": 99, "HR": 58, "HT": 96, "HU": 101, "ID": 104,
    "IE": 107, "IL": 110, "IM": 238, "IN": 103, "IQ": 106, "IR": 105, "IS": 109, "IT": 111, "JE": 236, "JM": 112, "JO": 114, "JP": 113,
    "KE": 171, "KG": 172, "KH": 41, "KI": 173, "KM": 51, "KN": 252, "KP": 54, "KR": 55, "KW": 115, "KY": 44, "KZ": 45, "LA": 116,
    "LB": 119, "LC": 251, "LI": 122, "LK": 199, "LR": 120, "LS": 117, "LT": 123, "LU": 124, "LV": 118, "LY": 121, "MA": 134, "MC": 144,
    "MD": 143, "ME": 194, "MF": 259, "MG": 127, "MH": 135, "MK": 126, "ML": 131, "MM": 147, "MN": 145, "MO": 125, "MQ": 136, "MR": 137,
    "MS": 146, "MT": 132, "MU": 138, "MV": 130, "MW": 129, "MX": 140, "MY": 128, "MZ": 142, "NA": 148, "NC": 157, "NE": 152, "NF": 155,
    "NG": 153, "NI": 151, "NL": 98, "NO": 156, "NP": 150, "NR": 149, "NU": 154, "NZ": 158, "OM": 159, "PA": 161, "PE": 165, "PF": 167,
    "PG": 162, "PH": 76, "PK": 163, "PL": 168, "PN": 166, "PR": 169, "PS": 234, "PT": 1, "PW": 160, "PY": 164, "QA": 170, "RE": 179,
    "RO": 180, "RS": 195, "RU": 182, "RW": 181, "SA": 12, "SB": 188, "SC": 191, "SD": 201, "SE": 202, "SG": 196, "SH": 183, "SI": 69,
    "SK": 68, "SL": 193, "SM": 184, "SN": 192, "SO": 198, "SR": 204, "ST": 185, "SV": 63, "SX": 261, "SY": 197, "SZ": 200, "TC": 215,
    "TD": 46, "TG": 210, "TH": 205, "TJ": 206, "TK": 211, "TL": 208, "TM": 216, "TN": 214, "TO": 212, "TR": 217, "TT": 209, "TV": 218,
    "TW": 78, "TZ": 207, "UA": 219, "UG": 220, "US": 71, "UY": 221, "UZ": 222, "VA": 224, "VC": 186, "VE": 225, "VG": 232, "VI": 227,
    "VN": 226, "VU": 223, "WF": 229, "WS": 190, "XK": 233, "YE": 102, "YT": 139, "ZA": 3, "ZM": 230, "ZW": 231,
}


def id_pais(codigo) -> int:
    c = (codigo or "PT").strip().upper()
    if c not in PAISES:
        raise ErroFaturacao(f"o Moloni não tem o país «{c}»: corrija o país na morada", permanente=True)
    return PAISES[c]


def achatar(obj, prefixo: str = "") -> dict:
    """{"products": [{"taxes": [{"tax_id": 3}]}]} → {"products[0][taxes][0][tax_id]": 3}"""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(achatar(v, f"{prefixo}[{k}]" if prefixo else str(k)))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out.update(achatar(v, f"{prefixo}[{i}]"))
    else:
        out[prefixo] = obj
    return out


@registar
class Moloni(Adaptador):
    nome = "moloni"
    rotulo = "Moloni"

    def __init__(self, cfg, guardar=None, transporte=None):
        super().__init__(cfg, guardar, transporte)
        if self.transporte is None:
            import requests
            self.transporte = requests.Session()
        self._taxas: Optional[list] = None
        self._series: Optional[list] = None

    # ── autenticação ─────────────────────────────────────────────────────────

    def _grant(self, params: dict) -> str:
        r = self.transporte.get(f"{API}/grant/", params={"client_id": self.cfg.get("client_id"),
                                                         "client_secret": self.cfg.get("client_secret"), **params},
                                timeout=20)
        try:
            d = r.json()
        except ValueError:
            d = {}
        if "access_token" not in d:
            raise ErroFaturacao("o Moloni recusou as credenciais da ligação (verifique o utilizador de integração, "
                                "a palavra-passe e a app de programador)", permanente=True,
                                resposta={k: v for k, v in d.items() if k != "access_token"})
        self.cfg["access_token"] = d["access_token"]
        self.cfg["refresh_token"] = d.get("refresh_token") or self.cfg.get("refresh_token", "")
        self.cfg["token_expira"] = time.time() + int(d.get("expires_in", 3600))
        self.guardar({"access_token": self.cfg["access_token"], "refresh_token": self.cfg["refresh_token"],
                      "token_expira": self.cfg["token_expira"]})
        return d["access_token"]

    def _token(self, forcar: bool = False) -> str:
        if not forcar and self.cfg.get("access_token") and float(self.cfg.get("token_expira") or 0) > time.time() + 60:
            return self.cfg["access_token"]
        if self.cfg.get("refresh_token") and not forcar:
            try:
                return self._grant({"grant_type": "refresh_token", "refresh_token": self.cfg["refresh_token"]})
            except ErroFaturacao:
                pass   # refresh caducado: volta a entrar com o utilizador de integração
        return self._grant({"grant_type": "password", "username": self.cfg.get("utilizador"),
                            "password": self.cfg.get("palavra_passe")})

    def _post(self, endpoint: str, dados: Optional[dict] = None):
        corpo = achatar({"company_id": self.cfg.get("empresa_id"), **(dados or {})})
        url = f"{API}/{endpoint}/"
        for tentativa in (1, 2):
            try:
                r = self.transporte.post(url, params={"access_token": self._token(forcar=tentativa == 2)},
                                         data=corpo, timeout=30)
            except Exception as e:  # noqa: BLE001 — rede: a fila volta a tentar
                raise ErroFaturacao(f"Moloni {endpoint}: sem ligação ({e.__class__.__name__})", permanente=False)
            if r.status_code == 401 and tentativa == 1:
                continue
            if r.status_code == 429 or r.status_code >= 500:
                raise ErroFaturacao(f"Moloni {endpoint}: HTTP {r.status_code}", permanente=False)
            if r.status_code >= 400:
                raise ErroFaturacao(f"Moloni {endpoint}: HTTP {r.status_code} {r.text[:300]}", permanente=True)
            try:
                return r.json()
            except ValueError:
                raise ErroFaturacao(f"Moloni {endpoint}: resposta que não é JSON", permanente=False)
        raise ErroFaturacao(f"Moloni {endpoint}: token recusado duas vezes", permanente=True)

    @staticmethod
    def _valido(res, oque: str) -> dict:
        if isinstance(res, dict) and res.get("valid") == 1:
            return res
        avisos = res if isinstance(res, list) else [res]
        texto = "; ".join(str((a or {}).get("description") or a) if isinstance(a, dict) else str(a)
                          for a in avisos)[:500]
        raise ErroFaturacao(f"o Moloni recusou {oque}: {texto}", permanente=True, resposta=res)

    # ── leitura da empresa ───────────────────────────────────────────────────

    def testar_ligacao(self) -> dict:
        r = self._post("companies/getOne")
        if not isinstance(r, dict) or not r.get("company_id"):
            raise ErroFaturacao("o Moloni não devolveu a empresa — confirme o «ID da empresa»", resposta=r)
        return {"ok": True, "empresa": r.get("name"), "nif": r.get("vat")}

    def opcoes(self) -> dict:
        def lista(ep, campos):
            r = self._post(ep)
            return [{c: x.get(c) for c in campos} for x in (r if isinstance(r, list) else [])]
        return {
            "series": lista("documentSets/getAll", ("document_set_id", "name")),
            "taxas": lista("taxes/getAll", ("tax_id", "name", "value", "fiscal_zone", "saft_type")),
            "prazos": lista("maturityDates/getAll", ("maturity_date_id", "name", "days")),
            "metodos_pagamento": lista("paymentMethods/getAll", ("payment_method_id", "name")),
            "metodos_envio": lista("deliveryMethods/getAll", ("delivery_method_id", "name")),
            "unidades": lista("measurementUnits/getAll", ("unit_id", "name", "short_name")),
            "categorias": lista("productCategories/getAll", ("category_id", "name")),
        }

    # 23-12-2026: expedição e viatura do bloco «Entrega e transporte» (a viatura cria-se no Moloni se não existir)
    def _metodo_envio(self, expedicao: str) -> Optional[int]:
        if expedicao:
            try:
                r = self._post("deliveryMethods/getAll")
                for x in (r if isinstance(r, list) else []):
                    if (x.get("name") or "").strip().lower() == expedicao.strip().lower():
                        return int(x["delivery_method_id"])
                res = self._post("deliveryMethods/insert", {"name": expedicao})
                if isinstance(res, dict) and res.get("delivery_method_id"):
                    return int(res["delivery_method_id"])
            except ErroFaturacao:
                pass
        return int(self.cfg["metodo_envio_id"]) if self.cfg.get("metodo_envio_id") else None

    def _viatura(self, matricula: str) -> Optional[int]:
        alvo = matricula.replace("-", "").replace(" ", "").upper()
        try:
            r = self._post("vehicles/getAll")
            for x in (r if isinstance(r, list) else []):
                if (x.get("number_plate") or "").replace("-", "").replace(" ", "").upper() == alvo:
                    return int(x["vehicle_id"])
            res = self._post("vehicles/insert", {"description": matricula, "number_plate": matricula})
            if isinstance(res, dict) and res.get("vehicle_id"):
                return int(res["vehicle_id"])
        except ErroFaturacao:
            pass
        return None

    def _serie(self, tipo: str, series: Optional[dict] = None) -> int:
        base = SERIE_BASE.get(tipo, "")
        nome = ((series or {}).get(tipo) or self.cfg.get(f"serie_{tipo}")
                or (base and ((series or {}).get(base) or self.cfg.get(f"serie_{base}"))) or "").strip().upper()
        if not nome:
            raise ErroFaturacao(f"a ligação não tem série para «{tipo}»")
        if self._series is None:
            r = self._post("documentSets/getAll")
            self._series = r if isinstance(r, list) else []
        for s in self._series:
            if str(s.get("name", "")).strip().upper() == nome:
                return int(s["document_set_id"])
        raise ErroFaturacao(f"a série «{nome}» não existe no Moloni")

    def _taxa_id(self, pct: float) -> int:
        if self._taxas is None:
            r = self._post("taxes/getAll")
            self._taxas = r if isinstance(r, list) else []
        zona = (self.cfg.get("zona_fiscal") or "PT").upper()
        for t in self._taxas:
            if abs(float(t.get("value") or 0) - pct) < 0.001 and str(t.get("fiscal_zone") or "PT").upper() == zona:
                return int(t["tax_id"])
        raise ErroFaturacao(f"não há taxa de IVA de {pct:g} % (zona {zona}) no Moloni")

    def _ecotaxa_id(self, nome: str = "Ecovalor REEE") -> int:
        """O imposto do Moloni de uma taxa ambiental (tipo 3: valor por artigo), um por fluxo. Cria-o na 1.ª vez
        (22-12-2026; várias taxas a 23-12)."""
        ids = self.__dict__.setdefault("_eco_ids", {})
        if nome in ids:
            return ids[nome]
        if self._taxas is None:
            r = self._post("taxes/getAll")
            self._taxas = r if isinstance(r, list) else []
        zona = (self.cfg.get("zona_fiscal") or "PT").upper()
        alvo = nome.lower().replace("eco valor", "ecovalor")
        t = next((t for t in self._taxas if int(t.get("type") or 0) == 3 and str(t.get("fiscal_zone") or "PT").upper() == zona
                  and str(t.get("name") or "").lower().replace("eco valor", "ecovalor").startswith(alvo)), None)
        if not t and nome == "Ecovalor REEE":   # a criada a 22-12 (ou uma antiga só «ecovalor»/«eco…»)
            t = next((t for t in self._taxas if int(t.get("type") or 0) == 3 and str(t.get("fiscal_zone") or "PT").upper() == zona
                      and str(t.get("name") or "").lower().replace("eco valor", "ecovalor").strip() in ("ecovalor", "ecotaxa")), None)
        if t:
            tid = int(t["tax_id"])
        else:
            res = self._valido(self._post("taxes/insert", {"name": nome[:50], "value": 0, "type": 3, "saft_type": 3,
                                                           "fiscal_zone": zona, "active_by_default": 0,
                                                           "exemption_reason": ""}), f"a ecotaxa «{nome}»")
            tid = int(res["tax_id"])
            self._taxas = None
        ids[nome] = tid
        return tid

    def _ecotaxas(self, l: Linha) -> dict:
        d = {k: v for k, v in (l.ecotaxas or {}).items() if v and v > 0}
        if not d and l.ecovalor > 0:
            d = {"Ecovalor REEE": l.ecovalor}
        return d

    def _impostos_linha(self, l: Linha, artigo: bool = False) -> list[dict]:
        """Os impostos de uma linha: as taxas ambientais primeiro (valor por unidade, uma por fluxo), depois o IVA
        sobre preço + taxas."""
        out = []
        for nome, v in sorted(self._ecotaxas(l).items()):
            out.append({"tax_id": self._ecotaxa_id(nome), "value": round(v, 4), "order": len(out), "cumulative": 0})
        if l.taxa_iva > 0:
            iva = {"tax_id": self._taxa_id(l.taxa_iva), "order": len(out), "cumulative": 1 if out else 0}
            # nas linhas de documento o valor vai sempre: com ecovalor numa linha, o Moloni exige-o em todas («2 value 0 0»,
            # 28-12-2026 — uma fatura com artigos com e sem ecovalor era recusada)
            iva["value"] = round(l.preco_unitario * l.taxa_iva / 100, 4) if artigo and not out else round(l.taxa_iva, 4)
            out.append(iva)
        return out

    # ── fichas ───────────────────────────────────────────────────────────────

    def _proximo_numero_cliente(self) -> str:
        """O Moloni não atribui o código: lê-se a sequência numérica da empresa (o 99999 do Consumidor Final fica
        de fora, como no portal)."""
        maior, offset = 0, 0
        while offset <= 5000:
            r = self._post("customers/getAll", {"qty": 50, "offset": offset})
            if not isinstance(r, list) or not r:
                break
            for c in r:
                n = str(c.get("number") or "").strip()
                if n.isdigit() and int(n) < 90000:
                    maior = max(maior, int(n))
            offset += 50
        return str(maior + 1).zfill(int(self.cfg.get("largura_codigo_cliente") or 5))

    def garantir_cliente(self, c: Cliente) -> str:
        if c.id_externo:
            return c.id_externo
        nif = limpar_nif(c.nif, c.pais) or CONSUMIDOR_FINAL
        ja = self._post("customers/getByVat", {"vat": nif})
        if isinstance(ja, list) and ja:
            return str(ja[0]["customer_id"])
        if nif == CONSUMIDOR_FINAL:
            raise ErroFaturacao("não existe a ficha «Consumidor Final» (999999990) no Moloni")
        for campo in ("prazo_id", "metodo_pagamento_id", "metodo_envio_id"):
            if not self.cfg.get(campo):
                raise ErroFaturacao(f"falta escolher «{campo}» na ligação (botão «Ler opções do programa»)")
        res = self._post("customers/insert", {
            "vat": nif, "number": self._proximo_numero_cliente(), "name": c.nome[:100], "email": c.email,
            "address": c.morada or "—", "zip_code": c.codigo_postal or "0000-000", "city": c.cidade or "—",
            "country_id": id_pais(c.pais), "language_id": 1, "phone": c.telefone,
            "maturity_date_id": int(self.cfg["prazo_id"]), "payment_method_id": int(self.cfg["metodo_pagamento_id"]),
            "delivery_method_id": int(self.cfg["metodo_envio_id"]),
            "payment_day": 0, "discount": 0, "credit_limit": 0, "salesman_id": 0,
        })
        res = self._valido(res, f"o cliente {c.nome}")
        return str(res["customer_id"])

    def _ecotaxa_no_artigo(self, pid: str, l: Linha) -> None:
        """O Moloni recusa a ecotaxa numa linha («14 taxes») se o artigo não a tiver: acrescenta-a ao artigo."""
        feitos = self.__dict__.setdefault("_eco_artigos", set())
        eco = self._ecotaxas(l)
        chave = (pid, tuple(sorted(eco)))
        if not eco or chave in feitos:
            return
        precisas = {self._ecotaxa_id(n) for n in eco}
        pr = self._post("products/getOne", {"product_id": int(pid)}) or {}
        taxas = pr.get("taxes") or []
        if not precisas <= {int(t.get("tax_id") or 0) for t in taxas}:
            corpo = {"product_id": int(pid), "category_id": int(pr.get("category_id") or self.cfg["categoria_id"]),
                     "type": int(pr.get("type") or 1), "name": pr.get("name") or l.nome[:200],
                     "reference": pr.get("reference") or l.codigo[:50], "price": float(pr.get("price") or l.preco_unitario),
                     "unit_id": int(pr.get("unit_id") or self.cfg["unidade_id"]), "has_stock": int(pr.get("has_stock") or 0),
                     "taxes": self._impostos_linha(l, artigo=True)}
            if l.taxa_iva <= 0:
                corpo["exemption_reason"] = pr.get("exemption_reason") or l.motivo_isencao
            self._valido(self._post("products/update", corpo), f"a ecotaxa no artigo {l.codigo}")
        feitos.add(chave)

    def garantir_artigo(self, l: Linha) -> str:
        if l.id_externo:
            self._ecotaxa_no_artigo(l.id_externo, l)
            return l.id_externo
        ja = self._post("products/getByReference", {"reference": l.codigo, "exact": 1})
        if isinstance(ja, list):
            for p in ja:
                if str(p.get("reference")) == l.codigo:
                    self._ecotaxa_no_artigo(str(p["product_id"]), l)
                    return str(p["product_id"])
        for campo in ("categoria_id", "unidade_id"):
            if not self.cfg.get(campo):
                raise ErroFaturacao(f"falta escolher «{campo}» na ligação (botão «Ler opções do programa»)")
        corpo = {"category_id": int(self.cfg["categoria_id"]), "type": 2 if l.servico else 1, "name": l.nome[:200],
                 "reference": l.codigo[:50], "price": round(l.preco_unitario, 6), "unit_id": int(self.cfg["unidade_id"]),
                 "has_stock": 1 if (self.cfg.get("sinc_inventario") and not l.servico) else 0, "summary": l.resumo[:200]}
        impostos = self._impostos_linha(l, artigo=True)
        if impostos:
            corpo["taxes"] = impostos
        if l.taxa_iva <= 0:
            corpo["exemption_reason"] = l.motivo_isencao
        res = self._valido(self._post("products/insert", corpo), f"o artigo {l.codigo}")
        return str(res["product_id"])

    # ── documentos ───────────────────────────────────────────────────────────

    def _linhas(self, p: Pedido, relacionados: Optional[dict] = None) -> list[dict]:
        out = []
        for i, l in enumerate(p.linhas):
            pid = self.garantir_artigo(l)
            l.id_externo = str(pid)
            linha = {"product_id": int(pid), "name": l.nome[:200], "summary": l.resumo[:200], "qty": l.quantidade,
                     "price": round(l.preco_unitario, 6), "discount": round(l.desconto_pct, 2), "order": i}
            impostos = self._impostos_linha(l)
            if impostos:
                linha["taxes"] = impostos
            if l.taxa_iva <= 0:
                linha["exemption_reason"] = l.motivo_isencao
            origem = self._linha_origem(relacionados, str(pid), l, p.tipo == "nota_credito")
            if origem:
                linha["related_id"] = origem
            elif p.tipo == "nota_debito":
                raise ErroFaturacao(f"«{l.nome}» não está na fatura associada: na nota de débito só entram artigos dela",
                                    permanente=True)
            out.append(linha)
        return out

    @staticmethod
    def _linhas_origem(doc) -> dict:
        """As linhas da fatura de origem por artigo. O mesmo artigo pode estar em várias linhas (28-12-2026: só se
        guardava a última e o Moloni recusava a nota de crédito — «2 qty», «5 related_id»)."""
        out: dict = {}
        for x in (doc or {}).get("products", []):
            if x.get("document_product_id"):
                iva = sum(float(t.get("value") or 0) for t in x.get("taxes") or []
                          if int((t.get("tax") or {}).get("type") or t.get("type") or 1) == 1)
                out.setdefault(str(x.get("product_id")), []).append(
                    {"id": x["document_product_id"], "qtd": float(x.get("qty") or 0),
                     "preco": float(x.get("price") or 0), "iva": iva})
        return out

    @staticmethod
    def _linha_origem(relacionados: Optional[dict], pid: str, l: Linha, gasta: bool):
        """A linha de origem que corresponde a esta: com quantidade por creditar, a mesma taxa e o preço mais perto."""
        linhas = (relacionados or {}).get(pid) or []
        if not linhas:
            return None
        def ordem(x):
            return (gasta and x["qtd"] + 1e-6 < l.quantidade, abs(x["iva"] - l.taxa_iva) > 0.001,
                    abs(x["preco"] - l.preco_unitario), abs(x["qtd"] - l.quantidade))
        x = min(linhas, key=ordem)
        if gasta:
            x["qtd"] -= l.quantidade
        return x["id"]

    @staticmethod
    def _total(p: Pedido) -> float:
        return round(sum((l.quantidade * l.preco_unitario * (1 - l.desconto_pct / 100) + l.quantidade * l.ecovalor)
                         * (1 + l.taxa_iva / 100) for l in p.linhas), 2)

    def _procurar_por_referencia(self, tipo: str, referencia: str) -> Optional[dict]:
        """Idempotência: o nome interno do Orbit vai em `our_reference`. Uma falha a meio (o Moloni gravou, a
        resposta perdeu-se) não pode dar duas faturas."""
        r = self._post(f"{MODULO[tipo]}/getAll", {"our_reference": referencia, "qty": 50})
        for d in (r if isinstance(r, list) else []):
            if str(d.get("our_reference") or "") == referencia:
                return d
        return None

    def _resultado(self, doc: dict, ja_existia: bool = False) -> Resultado:
        estado = {0: "rascunho", 1: "emitido"}.get(int(doc.get("status") or 0), "emitido")
        if doc.get("status") in (2, "2") or doc.get("canceled") in (1, "1"):
            estado = "anulado"
        numero = ""
        if doc.get("number"):
            serie = (doc.get("document_set") or {}).get("name") or doc.get("document_set_name") or ""
            numero = f"{serie}/{doc['number']}".strip("/")
        # O ATCUD = <código de validação da série>-<número>. O Moloni devolve-o em `atcud` nos documentos
        # recentes; se não vier, compõe-se a partir da série.
        atcud = doc.get("atcud") or ""
        if not atcud and doc.get("number"):
            cod = (doc.get("document_set") or {}).get("validation_code") or \
                  (doc.get("document_set") or {}).get("atcud_code") or ""
            atcud = f"{cod}-{doc['number']}" if cod else ""
        return Resultado(id_externo=str(doc.get("document_id")), numero=numero, atcud=atcud, estado=estado,
                         total=float(doc.get("net_value") or doc.get("gross_value") or 0), ja_existia=ja_existia,
                         bruto={k: doc.get(k) for k in ("document_id", "number", "status", "date", "gross_value",
                                                         "net_value", "our_reference", "customer_id",
                                                         "transport_code", "at_code")})

    def obter(self, tipo: str, id_externo: str) -> Resultado:
        r = self._post("documents/getOne", {"document_id": int(id_externo)})
        doc = r[0] if isinstance(r, list) and r else r
        if not isinstance(doc, dict) or not doc.get("document_id"):
            raise ErroFaturacao(f"o documento {id_externo} não existe no Moloni", resposta=r)
        return self._resultado(doc)

    def emitir(self, p: Pedido) -> Resultado:
        p.cliente.nif = limpar_nif(p.cliente.nif, p.cliente.pais)
        validar_pedido(p)
        ja = self._procurar_por_referencia(p.tipo, p.referencia)
        if ja:
            res = self.obter(p.tipo, str(ja["document_id"]))
            res.ja_existia = True
            if p.rascunho or res.estado != "rascunho":
                return res
            self.apagar_rascunho(p.tipo, res.id_externo)   # 30-12-2026: rascunho do ensaio — sai antes de emitir a sério
        cliente_id = int(self.garantir_cliente(p.cliente))
        p.cliente.id_externo = str(cliente_id)        # quem chama guarda-o, para não voltar a procurar
        relacionados = None
        corpo = {"document_set_id": self._serie(p.tipo, p.series), "customer_id": cliente_id, "date": p.data,
                 "expiration_date": p.vencimento or p.data, "our_reference": p.referencia[:60], "your_reference": (p.referencia_cliente or "")[:60],
                 "notes": p.notas[:1000], "financial_discount": 0, "special_discount": 0,
                 "status": 0 if p.rascunho else 1}
        if self.cfg.get("prazo_id"):
            corpo["maturity_date_id"] = int(self.cfg["prazo_id"])
        if p.tipo == "nota_credito":
            origem = self._post("documents/getOne", {"document_id": int(p.origem_id_externo)})
            origem = origem[0] if isinstance(origem, list) and origem else origem
            relacionados = self._linhas_origem(origem)
            # 21-12-2026: o valor ligado nunca passa o que a fatura tem em aberto no Moloni — numa fatura já paga
            # é 0 (a nota de crédito fica como crédito do cliente); com mais, o Moloni recusa («10 associated_id»)
            aberto = max(0.0, float((origem or {}).get("net_value") or (origem or {}).get("gross_value") or 0)
                         - float((origem or {}).get("reconciled_value") or 0))
            corpo["associated_documents"] = [{"associated_id": int(p.origem_id_externo),
                                              "value": round(min(p.origem_valor or self._total(p), aberto), 2)}]
            if p.motivo:
                corpo["notes"] = (p.motivo + ("\n" + p.notas if p.notas else ""))[:1000]
        if p.tipo == "nota_debito":   # 24-12-2026 (L3): no Moloni a nota de débito exige o documento associado
            origem = self._post("documents/getOne", {"document_id": int(p.origem_id_externo)})
            origem = origem[0] if isinstance(origem, list) and origem else origem
            # como na nota de crédito, cada linha aponta para a linha do mesmo artigo na fatura («related_id»)
            relacionados = self._linhas_origem(origem)
            corpo["associated_documents"] = [{"associated_id": int(p.origem_id_externo),
                                              "value": round(p.origem_valor or self._total(p), 2)}]
            if p.motivo:
                corpo["notes"] = (p.motivo + ("\n" + p.notas if p.notas else ""))[:1000]
        if p.associados and p.tipo in ("fatura", "fatura_recibo", "fatura_simplificada"):   # pró-forma e guias de origem (25-11)
            corpo["associated_documents"] = [{"associated_id": int(i), "value": round(float(v or 0), 2)}
                                             for i, v in p.associados if i]
        if p.transporte and p.tipo in ("guia", "guia_remessa", "fatura", "fatura_recibo"):   # 23-12-2026: a fatura também transporta
            t = p.transporte or {}
            corpo.update({k: v for k, v in {
                "delivery_datetime": t.get("inicio"),
                "delivery_departure_address": t.get("carga_morada"), "delivery_departure_city": t.get("carga_cidade"),
                "delivery_departure_zip_code": t.get("carga_cp"), "delivery_departure_country": id_pais(t.get("carga_pais")),
                "delivery_destination_address": t.get("descarga_morada"), "delivery_destination_city": t.get("descarga_cidade"),
                "delivery_destination_zip_code": t.get("descarga_cp"),
                "delivery_destination_country": id_pais(t.get("descarga_pais")),
            }.items() if v})
            metodo = self._metodo_envio(t.get("expedicao"))
            if metodo:
                corpo["delivery_method_id"] = metodo
            if t.get("matricula"):
                viatura = self._viatura(t["matricula"])
                if viatura:
                    corpo["vehicle_id"] = viatura
                else:
                    corpo["notes"] = (f"Matrícula: {t['matricula']}" + ("\n" + corpo["notes"] if corpo.get("notes") else ""))[:1000]
            if p.tipo in GUIAS:
                corpo.pop("expiration_date", None)
        if p.tipo in ("fatura_recibo", "fatura_simplificada"):
            if not self.cfg.get("metodo_pagamento_id"):
                raise ErroFaturacao("falta o método de pagamento da ligação para emitir faturas-recibo e simplificadas")
            # 24-12-2026 (L3): os pagamentos escritos no documento (método, data, valor); sem eles, um só pelo total
            linhas = [{"payment_method_id": self._metodo_id(x), "date": x.get("data") or p.data,
                       "value": round(x["valor"], 2), "notes": (x.get("observacoes") or "")[:250]}
                      for x in (p.pagamentos or []) if x.get("valor")]
            if not linhas or abs(sum(x["value"] for x in linhas) - self._total(p)) > 0.01:
                linhas = [{"payment_method_id": int(self.cfg["metodo_pagamento_id"]), "date": p.data,
                           "value": self._total(p)}]
            corpo["payments"] = linhas
            corpo["expiration_date"] = p.data
        corpo["products"] = self._linhas(p, relacionados)
        res = self._valido(self._post(f"{MODULO[p.tipo]}/insert", corpo), f"o documento {p.referencia}")
        return self.obter(p.tipo, str(res["document_id"]))

    def apagar_rascunho(self, tipo: str, id_externo: str) -> None:
        atual = self.obter(tipo, id_externo)
        if atual.estado != "rascunho":
            raise ErroFaturacao(f"o documento {id_externo} já não é rascunho ({atual.estado}) — não se apaga; "
                                f"corrige-se com nota de crédito")
        self._valido(self._post(f"{MODULO[tipo]}/delete", {"document_id": int(id_externo)}),
                     f"apagar o rascunho {id_externo}")

    def obter_pdf(self, tipo: str, id_externo: str) -> str:
        r = self._post("documents/getPDFLink", {"document_id": int(id_externo), "signed": 0})
        url = (r or {}).get("url") if isinstance(r, dict) else None
        if not url:
            raise ErroFaturacao(f"o Moloni não deu o PDF do documento {id_externo}", permanente=False)
        return url

    # 23-12-2026 (L1): o método de pagamento do Orbit → o do Moloni, pelo id escrito no método ou pelo nome
    _GRUPOS_METODO = [("mbway", ("mbway", "mb way")), ("multibanco", ("multibanco",)), ("numerario", ("numerario", "cash", "dinheiro")),
                      ("transferencia", ("transfer", "wire")), ("cheque", ("cheque", "bank draft")),
                      ("cartao", ("cartao", "card", "credito", "debito"))]

    @staticmethod
    def _norm(t):
        import unicodedata
        return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn").strip()

    def _metodo_id(self, linha) -> int:
        if str(linha.get("id") or "").isdigit():
            return int(linha["id"])
        if not hasattr(self, "_metodos"):
            self._metodos = [(m["payment_method_id"], self._norm(m["name"])) for m in (self._post("paymentMethods/getAll", {}) or [])]
        nomes = {self._norm(linha.get("rotulo")), self._norm(linha.get("metodo"))}
        for mid, n in self._metodos:
            if n in nomes:
                return int(mid)
        for _g, chaves in self._GRUPOS_METODO:
            if any(any(k in n for k in chaves) for n in nomes):
                for mid, n in self._metodos:
                    if any(k in n for k in chaves):
                        return int(mid)
                break
        return int(self.cfg["metodo_pagamento_id"])

    def registar_pagamento(self, cliente_id, data, valor, documentos, referencia="", notas="", rascunho=False, series=None,
                           pagamentos=None, desconto=0, pago=None):
        if not self.cfg.get("metodo_pagamento_id"):
            raise ErroFaturacao("falta o método de pagamento da ligação para emitir recibos")
        pago = round(valor if pago is None else pago, 2)
        linhas = [{"payment_method_id": self._metodo_id(p), "date": p.get("data") or data, "value": round(p["valor"], 2),
                   "notes": (p.get("observacoes") or "")[:250]} for p in (pagamentos or []) if p.get("valor")]
        if not linhas or abs(sum(x["value"] for x in linhas) - pago) > 0.01:
            linhas = [{"payment_method_id": int(self.cfg["metodo_pagamento_id"]), "date": data, "value": pago}]
        corpo = {"document_set_id": self._serie("recibo", series), "customer_id": int(cliente_id), "date": data,
                 "our_reference": referencia[:60], "notes": notas[:1000], "status": 0 if rascunho else 1,
                 "net_value": pago, "financial_discount": round(desconto or 0, 2), "payments": linhas,
                 "associated_documents": [{"associated_id": int(d), "value": round(v, 2)} for d, v in documentos]}
        if referencia:
            ja = self._procurar_por_referencia("recibo", referencia)
            if ja:
                res = self.obter("recibo", str(ja["document_id"]))
                res.ja_existia = True
                return res
        res = self._valido(self._post("receipts/insert", corpo), f"o recibo {referencia}")
        return self.obter("recibo", str(res["document_id"]))

    def alterados_desde(self, desde: str) -> list[Resultado]:
        """Documentos mudados desde `desde` (AAAA-MM-DD HH:MM:SS): anulações e recibos feitos no próprio Moloni."""
        try:
            r = self._post("documents/getModifiedSince", {"lastmodified": desde})
        except ErroFaturacao as e:
            if not e.permanente:
                raise
            r = [d for d in (self._post("documents/getAll", {"qty": 50}) or [])
                 if str(d.get("lastmodified") or "") >= desde]
        return [self._resultado(d) for d in (r if isinstance(r, list) else []) if d.get("document_id")]


    # ── sincronização bidireccional (25-11-2026, docs/PLANO-SINCRONIZACAO-MOLONI-STOCK-COMPRAS.md) ─────────────
    def _todos(self, endpoint: str, dados: Optional[dict] = None, por_pagina: int = 50, maximo: int = 2000) -> list:
        """getAll paginado (qty/offset)."""
        out, offset = [], 0
        while offset < maximo:
            r = self._post(endpoint, {**(dados or {}), "qty": por_pagina, "offset": offset})
            lote = r if isinstance(r, list) else []
            out += lote
            if len(lote) < por_pagina:
                break
            offset += por_pagina
        return out

    def armazens(self) -> list[dict]:
        return [{"id": str(w["warehouse_id"]), "nome": w.get("title") or w.get("name") or str(w["warehouse_id"]),
                 "principal": bool(w.get("is_default"))} for w in (self._post("warehouses/getAll") or []) if w.get("warehouse_id")]

    def artigo_por_referencia(self, referencia: str) -> Optional[dict]:
        ja = self._post("products/getByReference", {"reference": referencia, "exact": 1})
        for p in (ja if isinstance(ja, list) else []):
            if str(p.get("reference")) == referencia:
                return p
        return None

    def garantir_controlo_stock(self, product_id: str) -> None:
        """Um artigo criado sem controlo de stock (antes de se ligar a sincronização) passa a ter controlo — sem isso
        o Moloni recusa os movimentos («5 product_id»)."""
        p = self._post("products/getOne", {"product_id": int(product_id)})
        p = (p[0] if isinstance(p, list) and p else p) or {}
        if not p or int(p.get("has_stock") or 0) == 1:
            return
        corpo = {"product_id": int(product_id), "category_id": int(p.get("category_id") or self.cfg.get("categoria_id") or 0),
                 "type": int(p.get("type") or 1), "name": p.get("name"), "reference": p.get("reference"),
                 "price": p.get("price") or 0, "unit_id": int(p.get("unit_id") or self.cfg.get("unidade_id") or 0),
                 "has_stock": 1, "stock": 0}
        if p.get("taxes"):
            corpo["taxes"] = [{"tax_id": t.get("tax_id"), "value": t.get("value"), "order": t.get("order", 0),
                               "cumulative": t.get("cumulative", 0)} for t in p["taxes"]]
        else:
            corpo["exemption_reason"] = p.get("exemption_reason") or self.cfg.get("motivo_isencao") or "M07"
        self._valido(self._post("products/update", corpo), f"o controlo de stock do artigo {p.get('reference')}")

    def movimentos_stock(self, dia: str, armazem_id: Optional[str] = None) -> list[dict]:
        """Movimentos de stock de um dia (AAAA-MM-DD), todos os armazéns ou um."""
        dados = {"date": dia}
        if armazem_id:
            dados["warehouse_id"] = int(armazem_id)
        return self._todos("productStocks/getAll", dados)

    def inserir_movimento(self, product_id: str, qty: float, armazem_id: str, data: str, notas: str) -> str:
        res = self._valido(self._post("productStocks/insert", {
            "product_id": int(product_id), "movement_date": data, "qty": round(qty, 4),
            "warehouse_id": int(armazem_id), "notes": notas[:250]}), f"o movimento de stock ({notas[:40]})")
        return str(res.get("product_stock_id") or res.get("id") or "")

    def fornecedores(self) -> list[dict]:
        return self._todos("suppliers/getAll")

    def _proximo_numero_fornecedor(self) -> str:
        try:
            r = self._post("suppliers/getNextNumber")
            return str((r or {}).get("number") or "")
        except ErroFaturacao:
            return ""

    def garantir_fornecedor(self, nome: str, nif: str, pais: str = "PT", morada: str = "", cp: str = "", cidade: str = "",
                            email: str = "", telefone: str = "", id_externo: Optional[str] = None) -> str:
        if id_externo:
            self._post("suppliers/update", {"supplier_id": int(id_externo), "name": nome[:100], "email": email,
                                            "address": morada or "—", "zip_code": cp or "0000-000", "city": cidade or "—",
                                            "phone": telefone, "vat": nif, "country_id": id_pais(pais),
                                            "language_id": 1})
            return str(id_externo)
        if nif:
            ja = self._post("suppliers/getByVat", {"vat": nif})
            if isinstance(ja, list) and ja:
                return str(ja[0]["supplier_id"])
        for campo in ("prazo_id", "metodo_pagamento_id", "metodo_envio_id"):
            if not self.cfg.get(campo):
                raise ErroFaturacao(f"falta escolher «{campo}» na ligação (botão «Ler opções do programa»)")
        res = self._valido(self._post("suppliers/insert", {
            "vat": nif or CONSUMIDOR_FINAL, "number": self._proximo_numero_fornecedor() or (nif or "F")[:20], "name": nome[:100],
            "email": email, "address": morada or "—", "zip_code": cp or "0000-000", "city": cidade or "—",
            "country_id": id_pais(pais), "language_id": 1, "phone": telefone,
            "maturity_date_id": int(self.cfg["prazo_id"]), "payment_method_id": int(self.cfg["metodo_pagamento_id"]),
            "delivery_method_id": int(self.cfg["metodo_envio_id"]), "discount": 0, "credit_limit": 0, "payment_day": 0,
            "qty_copies_document": 1,
        }), f"o fornecedor {nome}")
        return str(res["supplier_id"])

    def _linhas_compra(self, linhas: list) -> list[dict]:
        out = []
        for i, l in enumerate(linhas):
            pid = self.garantir_artigo(l)
            linha = {"product_id": int(pid), "name": l.nome[:200], "qty": l.quantidade, "price": round(l.preco_unitario, 6),
                     "discount": round(l.desconto_pct, 2), "order": i}
            impostos = self._impostos_linha(l)
            if impostos:
                linha["taxes"] = impostos
            if l.taxa_iva <= 0:
                linha["exemption_reason"] = l.motivo_isencao or "M07"
            out.append(linha)
        return out

    def inserir_compra(self, tipo: str, fornecedor_id: str, numero: str, data: str, vencimento: str, linhas: list,
                       referencia: str, serie: Optional[str] = None, notas: str = "") -> str:
        """tipo: «fatura_compra» (supplierInvoices) ou «encomenda_compra» (supplierPurchaseOrder)."""
        modulo = {"fatura_compra": "supplierInvoices", "encomenda_compra": "supplierPurchaseOrder"}[tipo]
        r = self._post(f"{modulo}/getAll", {"our_reference": referencia, "qty": 20})
        for d in (r if isinstance(r, list) else []):
            if str(d.get("our_reference") or "") == referencia:
                return str(d["document_id"])
        corpo = {"document_set_id": self._serie(tipo, {tipo: serie} if serie else None), "supplier_id": int(fornecedor_id),
                 "date": data, "expiration_date": vencimento or data, "our_reference": referencia[:60],
                 "your_reference": (numero or "")[:60], "notes": notas[:1000], "status": 1,
                 "financial_discount": 0, "special_discount": 0, "products": self._linhas_compra(linhas)}
        res = self._valido(self._post(f"{modulo}/insert", corpo), f"a compra {referencia}")
        return str(res["document_id"])

    def actualizar_preco_custo(self, product_id: str, preco: float) -> None:
        try:
            self._post("products/update", {"product_id": int(product_id), "price_purchase": round(preco, 6)})
        except ErroFaturacao:
            pass   # o custo é informativo; a compra está registada

    def compras_desde(self, tipo: str, desde: str) -> list[dict]:
        modulo = {"fatura_compra": "supplierInvoices", "encomenda_compra": "supplierPurchaseOrder"}[tipo]
        return [d for d in self._todos(f"{modulo}/getAll") if str(d.get("lastmodified") or d.get("date") or "") >= desde[:10]]

    def compra(self, tipo: str, document_id: str) -> dict:
        modulo = {"fatura_compra": "supplierInvoices", "encomenda_compra": "supplierPurchaseOrder"}[tipo]
        r = self._post(f"{modulo}/getOne", {"document_id": int(document_id)})
        return (r[0] if isinstance(r, list) and r else r) or {}

    def vendas_desde(self, desde: str) -> list[dict]:
        """Faturas, faturas-recibo e guias fechadas no Moloni desde `desde` (para as que não vieram do Orbit)."""
        out = []
        for tipo in ("fatura", "fatura_recibo", "fatura_simplificada", "nota_debito", "guia", "guia_remessa"):
            for d in self._todos(f"{MODULO[tipo]}/getAll"):
                if str(d.get("date") or "") >= desde[:10] and int(d.get("status") or 0) == 1:
                    d["_tipo"] = tipo
                    out.append(d)
        return out

    def documento(self, document_id: str) -> dict:
        r = self._post("documents/getOne", {"document_id": int(document_id)})
        return (r[0] if isinstance(r, list) and r else r) or {}
