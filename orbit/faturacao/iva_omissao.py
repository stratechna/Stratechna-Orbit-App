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
- Os isentos levam na própria ficha um modelo «IVA 0 % — <motivo>» com o motivo (vai ao programa certificado); o
  artigo tem prioridade sobre o grupo. O modelo M13 dos usados da JF fica como está.
- Cada empresa passa a ter o «Portugal Tax» como modelo de impostos de venda predefinido: um documento novo nasce a
  23 % em vez de sem IVA.

Correr: bench --site <s> execute orbit.faturacao.iva_omissao.aplicar --kwargs '{"gravar": 1, "isentos": {...}}'
Sem gravar = só diz o que faria.
"""
import frappe

from orbit.faturacao import isencao_artigo
from orbit.faturacao.iva_linha import garantir_modelo as modelo_taxa

ISENTOS_STRATECHNA = {"M0601002": "M07", "S9001001": "M02", "S9001003": "M02", "JUR-MORA": "M01", "JUR-ADMIN": "M01"}


def _raiz() -> str | None:
    r = frappe.get_all("Item Group", filters={"parent_item_group": ["in", ["", None]]}, pluck="name")
    return r[0] if r else None


def aplicar(gravar=0, taxa=23, isentos=None):
    gravar, taxa = int(gravar or 0), int(taxa)
    if isinstance(isentos, str):
        isentos = frappe.parse_json(isentos)
    isentos = isentos or {}
    relatorio = {"grupo": None, "linhas_grupo": [], "isentos": [], "predefinido": [], "sem_contas": []}
    raiz = _raiz()
    relatorio["grupo"] = raiz
    grupo = frappe.get_doc("Item Group", raiz)
    ja = [t.item_tax_template for t in grupo.get("taxes") or []]
    novas = []
    for empresa in frappe.get_all("Company", pluck="name"):
        modelo = modelo_taxa(empresa, taxa) if gravar else frappe.db.get_value(
            "Item Tax Template", {"company": empresa, "title": f"IVA venda {taxa} %"}) or f"(criar) IVA venda {taxa} %"
        if not modelo:
            relatorio["sem_contas"].append(empresa)
            continue
        if modelo not in ja:
            novas.append(modelo)
        # modelo de venda predefinido
        stct = frappe.get_all("Sales Taxes and Charges Template", filters={"company": empresa},
                              fields=["name", "is_default", "title"], order_by="creation")
        if stct and not any(s.is_default for s in stct):
            escolhido = next((s.name for s in stct if (s.title or "").startswith("Portugal Tax")), stct[0].name)
            relatorio["predefinido"].append(escolhido)
            if gravar:
                frappe.db.set_value("Sales Taxes and Charges Template", escolhido, "is_default", 1)
        for ref, cod in isentos.items():
            if not frappe.db.exists("Item", ref):
                continue
            titulo = f"IVA 0 % — {cod}"
            m = isencao_artigo.garantir_modelo(empresa, cod, titulo) if gravar else titulo
            item = frappe.get_doc("Item", ref)
            tem = {t.item_tax_template for t in item.get("taxes") or []}
            if m and m not in tem:
                relatorio["isentos"].append(f"{ref} → {m}")
                if gravar:
                    item.append("taxes", {"item_tax_template": m})
                    item.flags.ignore_permissions = True
                    item.save()
    # depois da omissão de cada empresa, todos os outros modelos (para nenhuma linha ser trocada ao gravar)
    for m in frappe.get_all("Item Tax Template", filters={"disabled": 0}, pluck="name", order_by="company, title"):
        if m not in ja and m not in novas:
            novas.append(m)
    relatorio["linhas_grupo"] = novas
    if gravar and novas:
        for m in novas:   # já com linhas: as novas vão para o fim, sem mexer na ordem existente
            grupo.append("taxes", {"item_tax_template": m})
        grupo.flags.ignore_permissions = True
        grupo.save()
    if gravar:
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
