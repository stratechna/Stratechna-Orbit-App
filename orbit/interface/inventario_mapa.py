"""Inventário de existências para ler e imprimir: PDF e Excel (30-12-2026, pedido do Vítor).

Ao lado do CSV e do XML da AT, em A. Tributária › Exportações. As mesmas linhas e a mesma data desses ficheiros
(`erp._inv_at_linhas`), por empresa e com todos os armazéns; aqui juntam-se a marca e, quando a data é a de hoje ou
posterior, os números de série que estão em armazém.
"""
import io
from html import escape as esc

import frappe


def _dados(empresa: str, data_fim: str) -> list:
    from orbit.interface.erp import _inv_at_linhas
    from orbit.inventario.series_falta import provisorio
    linhas = _inv_at_linhas(empresa, data_fim)
    cods = [x["codigo"] for x in linhas]
    itens = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", cods or [""]]}, fields=["name", "item_name", "brand", "has_serial_no"])}
    series: dict = {}
    if frappe.utils.getdate(data_fim) >= frappe.utils.getdate():
        armazens = frappe.get_all("Warehouse", filters={"company": empresa}, pluck="name")
        for s in frappe.get_all("Serial No", filters={"item_code": ["in", [c for c in cods if itens.get(c) and itens[c].has_serial_no] or [""]],
                                                      "status": "Active", "warehouse": ["in", armazens or [""]]},
                                fields=["name", "item_code"], order_by="name", limit_page_length=0):
            if not provisorio(s.name):
                series.setdefault(s.item_code, []).append(s.name)
    for x in linhas:
        i = itens.get(x["codigo"])
        x["marca"] = (i.brand if i else "") or ""
        x["designacao"] = (i.item_name if i else "") or x["descricao"]
        x["series"] = series.get(x["codigo"], [])
        x["unidade"] = "Un" if str(x["uom"]).lower() in ("nos", "unit", "unidade", "unidades", "un", "uni") else x["uom"]
    return linhas


def _metodo() -> str:
    m = frappe.db.get_single_value("Stock Settings", "valuation_method") or "FIFO"
    return {"FIFO": "custo FIFO (primeiro a entrar, primeiro a sair)", "Moving Average": "custo médio ponderado", "LIFO": "custo LIFO"}.get(m, m)


def excel(empresa: str, nif: str, data_fim: str, valorizado: bool) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    linhas = _dados(empresa, data_fim)
    wb = Workbook()
    f = wb.active
    f.title = "Inventário"
    data = frappe.utils.getdate(data_fim).strftime("%d-%m-%Y")
    f.append([f"Inventário de existências a {data}"])
    f.append([f"{empresa} · NIF {nif} · todos os armazéns" + (f" · valorização ao {_metodo()}, sem IVA" if valorizado else "")])
    f.append([])
    cab = ["Código", "Designação", "Marca", "Números de série", "Unidade", "Quantidade"] + (["Custo unitário (€)", "Valor (€)"] if valorizado else [])
    f.append(cab)
    for x in linhas:
        n = f.max_row + 1
        f.append([x["codigo"], x["designacao"], x["marca"], ", ".join(x["series"]), x["unidade"], x["qtd"]]
                 + ([f"=IF(F{n}=0,0,H{n}/F{n})", round(x["valor"], 2)] if valorizado else []))
        for c in f[n][:5]:      # um código ou nome começado por «=» é texto, nunca uma fórmula
            c.data_type = "s" if c.value not in (None, "") else c.data_type
    ult = f.max_row
    f.append(["Total", None, None, None, None, f"=SUM(F5:F{ult})" if linhas else 0] + ([None, f"=SUM(H5:H{ult})" if linhas else 0] if valorizado else []))
    letra = "Arial"
    for l in f.iter_rows(min_row=1):
        for c in l:
            c.font = Font(name=letra, size=10)
            c.alignment = Alignment(vertical="top", wrap_text=c.column in (2, 4) and c.row > 4)
    f["A1"].font = Font(name=letra, size=14, bold=True)
    for c in f[4]:
        c.font = Font(name=letra, size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="22303D")
    for c in f[f.max_row]:
        c.font = Font(name=letra, size=10, bold=True)
    for l in f.iter_rows(min_row=5, min_col=7, max_col=8) if valorizado else []:
        for c in l:
            c.number_format = '#,##0.00 "€"'
    for col, w in zip("ABCDEFGH", (18, 58, 14, 34, 10, 12, 18, 16)):
        f.column_dimensions[col].width = w
    f.freeze_panes = "A5"
    f.auto_filter.ref = f"A4:{'H' if valorizado else 'F'}{ult}"
    f.page_setup.orientation, f.page_setup.paperSize, f.page_setup.fitToWidth, f.page_setup.fitToHeight = "landscape", 9, 1, 0
    f.sheet_properties.pageSetUpPr.fitToPage = True
    f.print_title_rows = "4:4"
    f.oddFooter.right.text = "&P / &N"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def pdf(empresa: str, nif: str, data_fim: str, valorizado: bool) -> bytes:
    from frappe.utils.pdf import get_pdf
    from orbit.propostas.impressao import _imagem
    linhas = _dados(empresa, data_fim)
    # uma só marca com stock: o logótipo e a cor dela; várias: o nome da empresa
    marcas = {x["marca"] for x in linhas if x["marca"]}
    m = frappe.get_cached_doc("Brand", next(iter(marcas))) if len(marcas) == 1 else None
    cor = (m.get("orbit_cor") if m else None) or "#22303d"
    logo = _imagem(m.image) if m and m.image else None
    num = lambda v: f"{(v or 0):,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")  # noqa: E731
    eur = lambda v: f"{(v or 0):,.2f}".replace(",", " ").replace(".", ",") + " €"  # noqa: E731
    corpo = ""
    for x in linhas:
        sn = f'<div class="sn">{esc(", ".join(x["series"]))}</div>' if x["series"] else ""
        corpo += (f'<tr><td class="c">{esc(x["codigo"])}</td><td>{esc(x["designacao"])}{sn}</td>'
                  + (f'<td class="c">{esc(x["marca"])}</td>' if len(marcas) > 1 else "")
                  + f'<td class="n">{num(x["qtd"])} {esc(x["unidade"])}</td>'
                  + (f'<td class="n">{eur(x["valor"] / x["qtd"]) if x["qtd"] and x["valor"] else "—"}</td>'
                     f'<td class="n">{eur(x["valor"]) if x["valor"] else "—"}</td>' if valorizado else "") + "</tr>")
    sem_custo = sum(1 for x in linhas if not x["valor"]) if valorizado else 0
    corpo += (f'<tr class="tot"><td colspan="{3 if len(marcas) > 1 else 2}">Total · {len(linhas)} artigos</td><td class="n">{num(sum(x["qtd"] for x in linhas))}</td>'
              + (f'<td></td><td class="n">{eur(sum(x["valor"] for x in linhas))}</td>' if valorizado else "") + "</tr>")
    html = f"""<!DOCTYPE html><html lang="pt-PT"><head><meta charset="utf-8"><style>
      body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9pt; color: #161a1d; }}
      .topo {{ width: 100%; margin-bottom: 8px; }} .topo td {{ vertical-align: bottom; border: 0; padding: 0; }}
      img.logo {{ max-height: 16mm; max-width: 70mm; }} .marca {{ font-size: 13pt; font-weight: bold; color: {cor}; }}
      h1 {{ font-size: 16pt; margin: 0; color: {cor}; text-align: right; }} .sub {{ color: #555; text-align: right; font-size: 8.5pt; }}
      table.l {{ width: 100%; border-collapse: collapse; }} thead {{ display: table-header-group; }} tr {{ page-break-inside: avoid; }}
      table.l th {{ text-align: left; font-size: 7.5pt; text-transform: uppercase; color: #fff; background: {cor}; padding: 5px; }}
      table.l td {{ padding: 6px 5px; border-bottom: 1px solid #d5d8dc; vertical-align: top; }}
      td.c {{ white-space: nowrap; }} td.n, th.n {{ text-align: right !important; white-space: nowrap; }}
      .sn {{ font-family: 'DejaVu Sans Mono', monospace; font-size: 7.5pt; color: #555; margin-top: 2px; word-break: break-all; }}
      tr.tot td {{ font-weight: bold; border-top: 2px solid {cor}; border-bottom: 0; }} .nota {{ color: #555; font-size: 8pt; margin-top: 8px; }}
      table.assina {{ margin-top: 18mm; width: 100%; }} table.assina td {{ border-top: 1px solid #161a1d; color: #555; font-size: 8.5pt; padding-top: 4px; width: 45%; }}
      table.assina td.esp {{ border-top: 0; width: 10%; }}
    </style></head><body>
    <table class="topo"><tr><td>{f'<img class="logo" src="{esc(logo)}">' if logo else f'<div class="marca">{esc(empresa)}</div>'}</td><td><h1>Inventário de existências</h1>
      <div class="sub">{esc(empresa)} · NIF {esc(nif)}<br>a {frappe.utils.getdate(data_fim).strftime("%d-%m-%Y")} · todos os armazéns</div></td></tr></table>
    <table class="l"><thead><tr><th>Código</th><th>Designação / n.º de série</th>{'<th>Marca</th>' if len(marcas) > 1 else ''}<th class="n">Qtd</th>{'<th class="n">Custo unit.</th><th class="n">Valor</th>' if valorizado else ''}</tr></thead>
    <tbody>{corpo}</tbody></table>
    {f'<div class="nota">{sem_custo} artigo(s) sem custo registado («—»), fora do valor total.</div>' if sem_custo else ''}
    {f'<div class="nota">Valorização ao {_metodo()}, sem IVA.</div>' if valorizado else ''}
    <table class="assina"><tr><td>Responsável pelo inventário</td><td class="esp"></td><td>Data e assinatura</td></tr></table></body></html>"""
    return get_pdf(html, {"page-size": "A4", "margin-top": "12mm", "margin-bottom": "16mm", "margin-left": "11mm", "margin-right": "11mm",
                          "footer-right": "[page] / [topage]", "footer-font-size": "8", "footer-font-name": "DejaVu Sans"})
