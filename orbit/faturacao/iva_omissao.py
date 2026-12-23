"""IVA de venda por omissão dos artigos (23-12-2026, decisão do Vítor).

Os artigos chegavam ao Orbit sem IVA na ficha e as linhas ficavam com o do documento (0 % quando o documento não tinha
modelo). Decisão: na JF (Arnox, JFusados, Shopinox) e na Stratechna todos os artigos a 23 %, excepto os que o Moloni da
Stratechna tem isentos (M0601002 Deslocações M07, S9001001/S9001003 M02, JUR-MORA/JUR-ADMIN M01).

- ATENÇÃO: com IVA no artigo/grupo, o ERPNext, ao gravar, troca o modelo de qualquer linha que não esteja nessa lista
  (taxes_and_totals → «Item Tax template updated»). Por isso o grupo leva TODOS os modelos da empresa (venda, compras,
  M13, isentos), com «IVA venda 23 %» primeiro — é o primeiro que fica por omissão; os modelos novos juntam-se
  sozinhos (`modelo_criado`). Sem isto, as faturas de compra e o IVA mudado na linha voltavam a 23 %.
- A taxa vai para o grupo de artigos de topo (Item Group raiz, tabela «Impostos»), uma linha «IVA venda 23 %» por
  empresa: o ERPNext procura no artigo, depois sobe os grupos, e escolhe o modelo da empresa do documento — os 21 mil
  artigos e os que vierem a seguir herdam sem se gravar cada um.
- Só as quatro taxas por empresa (isento, 6, 13, 23 %; decisão do Vítor a 23-12): os isentos levam na ficha
  «IVA venda isento» e o motivo no campo «Motivo de isenção de IVA» do artigo; o «IVA 0 % — margem M13» e o
  «Portugal Tax» como modelo de artigo ficam desactivados, e os artigos/linhas por emitir que os usavam passam a
  «IVA venda isento» + M13.
- Cada empresa passa a ter o «Portugal Tax» como modelo de impostos de venda predefinido: um documento novo nasce a
  23 % em vez de sem IVA.

Correr: bench --site <s> execute orbit.faturacao.iva_omissao.aplicar --kwargs '{"gravar": 1, "isentos": {...}}'
Sem gravar = só diz o que faria.
"""
import frappe

from orbit.faturacao import isencao_artigo
from orbit.faturacao.base import codigo_motivo, opcao_motivo
from orbit.faturacao.iva_linha import LINHAS, garantir_modelo as modelo_taxa

ISENTOS_STRATECHNA = {"M0601002": "M07", "S9001001": "M02", "S9001003": "M02", "JUR-MORA": "M01", "JUR-ADMIN": "M01"}


def _raiz() -> str | None:
    r = frappe.get_all("Item Group", filters={"parent_item_group": ["in", ["", None]]}, pluck="name")
    return r[0] if r else None


def _empresa_de(modelo):
    return frappe.db.get_value("Item Tax Template", modelo, "company")


def _isento(empresa, gravar):
    return modelo_taxa(empresa, 0) if gravar else frappe.db.get_value(
        "Item Tax Template", {"company": empresa, "title": "IVA venda isento"}) or "(criar) IVA venda isento"


def _artigo_isento(ref, cod, empresas, relatorio, gravar):
    """O artigo fica com «IVA venda isento» de cada empresa e o motivo na ficha (sai qualquer outro modelo de venda)."""
    item = frappe.get_doc("Item", ref)
    antes = [t.item_tax_template for t in item.get("taxes") or []]
    depois = [m for m in antes if not (m.startswith("IVA 0 %") or m.startswith("Portugal Tax"))]
    for e in empresas:
        m = _isento(e, gravar)
        if m and m not in depois:
            depois.append(m)
    if depois != antes or codigo_motivo(item.get("orbit_motivo_isencao")) != cod:
        relatorio["isentos"].append(f"{ref} → isento {cod}")
        if gravar:
            item.set("taxes", [{"item_tax_template": m} for m in depois])
            if item.meta.has_field("orbit_motivo_isencao"):
                item.orbit_motivo_isencao = opcao_motivo(cod)
            item.flags.ignore_permissions = True
            item.save()


def aplicar(gravar=0, taxa=23, isentos=None):
    gravar, taxa = int(gravar or 0), int(taxa)
    if isinstance(isentos, str):
        isentos = frappe.parse_json(isentos)
    isentos = isentos or {}
    relatorio = {"grupo": None, "linhas_grupo": [], "isentos": [], "linhas_m13": 0, "desactivados": [],
                 "predefinido": [], "sem_contas": []}
    if gravar:
        isencao_artigo.garantir()   # o campo do motivo no artigo
    empresas = frappe.get_all("Company", pluck="name")

    # 1. modelos com motivo próprio (M13…) → «IVA venda isento» + o motivo no artigo e nas linhas por emitir
    extras = frappe.get_all("Item Tax Template", filters={"disabled": 0}, fields=["name", "title", "company", "orbit_motivo_isencao"])
    com_motivo = {e.name: codigo_motivo(e.orbit_motivo_isencao) for e in extras if codigo_motivo(e.orbit_motivo_isencao)}
    for modelo, cod in com_motivo.items():
        for ref in frappe.get_all("Item Tax", filters={"parenttype": "Item", "item_tax_template": modelo},
                                  pluck="parent", distinct=True):
            _artigo_isento(ref, cod, empresas, relatorio, gravar)
        isento = _isento(_empresa_de(modelo), gravar)
        for dt in LINHAS:
            pai = dt[:-5]
            for l in frappe.db.sql(f"""select l.name from `tab{dt}` l join `tab{pai}` p on p.name = l.parent
                                       where l.item_tax_template = %s and p.docstatus = 0""", modelo, as_dict=True):
                relatorio["linhas_m13"] += 1
                if gravar:
                    frappe.db.set_value(dt, l.name, {"item_tax_template": isento, "orbit_motivo_isencao": opcao_motivo(cod)},
                                        update_modified=False)
    # 2. isentos indicados (Stratechna: os do Moloni)
    for ref, cod in isentos.items():
        if frappe.db.exists("Item", ref):
            _artigo_isento(ref, cod, empresas, relatorio, gravar)
    # 3. só as quatro taxas de venda e as quatro de compra ficam activas
    for e in extras:
        if e.name in com_motivo or (e.title or "").startswith("Portugal Tax"):
            relatorio["desactivados"].append(e.name)
            if gravar:
                frappe.db.set_value("Item Tax Template", e.name, "disabled", 1)

    # 3b. documento sem impostos → as linhas de IVA vêm dos modelos dos artigos (opção do próprio ERPNext)
    if not frappe.db.get_single_value("Accounts Settings", "add_taxes_from_item_tax_template"):
        relatorio["impostos_dos_artigos"] = "ligar"
        if gravar:
            frappe.db.set_single_value("Accounts Settings", "add_taxes_from_item_tax_template", 1)

    # 4. grupo de topo: a omissão de cada empresa primeiro, depois todos os outros modelos activos
    raiz = _raiz()
    relatorio["grupo"] = raiz
    grupo = frappe.get_doc("Item Group", raiz)
    desactivados = set(relatorio["desactivados"])
    if gravar and desactivados:
        grupo.set("taxes", [t for t in grupo.get("taxes") or [] if t.item_tax_template not in desactivados])
    ja = [t.item_tax_template for t in grupo.get("taxes") or []]
    novas = []
    for empresa in empresas:
        modelo = modelo_taxa(empresa, taxa) if gravar else frappe.db.get_value(
            "Item Tax Template", {"company": empresa, "title": f"IVA venda {taxa} %"}) or f"(criar) IVA venda {taxa} %"
        if not modelo:
            relatorio["sem_contas"].append(empresa)
            continue
        if modelo not in ja:
            novas.append(modelo)
        # modelo de impostos do documento por omissão
        stct = frappe.get_all("Sales Taxes and Charges Template", filters={"company": empresa},
                              fields=["name", "is_default", "title"], order_by="creation")
        if stct and not any(s.is_default for s in stct):
            escolhido = next((s.name for s in stct if (s.title or "").startswith("Portugal Tax")), stct[0].name)
            relatorio["predefinido"].append(escolhido)
            if gravar:
                frappe.db.set_value("Sales Taxes and Charges Template", escolhido, "is_default", 1)
    for m in frappe.get_all("Item Tax Template", filters={"disabled": 0}, pluck="name", order_by="company, title"):
        if m not in ja and m not in novas and m not in desactivados:
            novas.append(m)
    relatorio["linhas_grupo"] = novas
    if gravar:
        for m in novas:
            grupo.append("taxes", {"item_tax_template": m})
        grupo.flags.ignore_permissions = True
        grupo.save()
        frappe.db.commit()
        frappe.clear_cache()
    return relatorio


def modelo_criado(doc, method=None):
    """Item Tax Template (after_insert): onde o grupo de topo já tem IVA, o modelo novo entra na lista (senão o ERPNext
    trocava-o ao gravar qualquer linha que o usasse)."""
    try:
        raiz = _raiz()
        if not raiz:
            return
        grupo = frappe.get_doc("Item Group", raiz)
        nomes = {t.item_tax_template for t in grupo.get("taxes") or []}
        if not nomes or doc.name in nomes:
            return
        grupo.append("taxes", {"item_tax_template": doc.name})
        grupo.flags.ignore_permissions = True
        grupo.save()
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: modelo de IVA {doc.name} no grupo de topo")
