"""Uma só lista de clientes (auditoria #6, 09-12-2026). O CRM manda.

- Cada empresa do CRM (CRM Organization) tem o seu cliente de vendas (Customer), criado ou actualizado sozinho
  quando a empresa é gravada: nome, NIF/NIPC, tipo (empresa/particular) e morada. Antes de criar, procura-se um
  cliente que já exista — o do campo «Cliente», depois pelo NIF, pela morada comum e pelo nome — para não nascerem
  duplicados.
- Cada contacto pertence a uma empresa. Um particular tem uma empresa própria com os mesmos dados, marcada
  «Particular (pessoa singular)» (`orbit_particular`); o cliente de vendas dela é do tipo «Individual».
- O Desk usa os mesmos clientes: cada empresa tem uma cópia em «HD Customer» (`orbit_organizacao`), com os
  contactos da empresa como membros, para o Helpdesk pôr o cliente no ticket pelo contacto. Ninguém edita a cópia
  à mão. Os clientes do Desk ligados às contas do portal (Stratechna) ficam como estão.
- A integração nativa do Frappe CRM (ERPNext CRM Settings) fica desligada: cria o cliente pelo nome, só quando o
  negócio chega a uma fase, e cruza-se com o funil de orçamentos do Orbit.
"""
from __future__ import annotations

import re

import frappe

ETIQUETA_PARTICULAR = "particular (auditoria #6)"


def _ativo() -> bool:
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.orbit_sem_cliente:
        return False
    return "erpnext" in frappe.get_installed_apps() and frappe.get_meta("CRM Organization").has_field("customer")


def _so_digitos(x) -> str:
    return re.sub(r"\s", "", str(x or "")).upper().removeprefix("PT")


def _existe(dt, nome) -> bool:
    return bool(nome) and bool(frappe.db.exists(dt, nome))


def _ligado_a_outra(cliente: str, org: str) -> bool:
    outra = frappe.db.get_value("CRM Organization", {"customer": cliente, "name": ["!=", org]}, "name")
    return bool(outra)


def _procurar_cliente(org) -> str | None:
    """O cliente de vendas desta empresa, se já existir (sem criar)."""
    if _existe("Customer", org.get("customer")):
        return org.customer
    nif = _so_digitos(org.get("nipc"))
    if nif:
        for c in frappe.get_all("Customer", filters={"tax_id": ["in", [nif, "PT" + nif]]}, pluck="name"):
            if not _ligado_a_outra(c, org.name):
                return c
    if org.get("address"):   # a importação ligou a mesma morada à empresa e ao cliente
        for c in frappe.get_all("Dynamic Link", filters={"parenttype": "Address", "parent": org.address,
                                                         "link_doctype": "Customer"}, pluck="link_name"):
            if _existe("Customer", c) and not _ligado_a_outra(c, org.name):
                return c
    for c in frappe.get_all("Customer", filters={"customer_name": org.organization_name}, pluck="name"):
        if not _ligado_a_outra(c, org.name):
            return c
    return None


def _ligar(parenttype: str, parent: str, link_doctype: str, link_name: str) -> None:
    """Acrescenta uma ligação (Dynamic Link) sem voltar a gravar o registo (sem ganchos em cadeia)."""
    if frappe.db.exists("Dynamic Link", {"parenttype": parenttype, "parent": parent, "link_doctype": link_doctype,
                                         "link_name": link_name}):
        return
    idx = (frappe.db.sql("select max(idx) from `tabDynamic Link` where parenttype=%s and parent=%s",
                         (parenttype, parent))[0][0] or 0) + 1
    frappe.get_doc({"doctype": "Dynamic Link", "parenttype": parenttype, "parentfield": "links", "parent": parent,
                    "link_doctype": link_doctype, "link_name": link_name, "idx": idx}).db_insert()


def _contactos_da_empresa(org: str) -> list[str]:
    """Ligados pela tabela de ligações ou só pelo campo «Empresa» (o «Associar» do CRM só preenche este)."""
    a = frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "link_doctype": "CRM Organization",
                                                "link_name": org}, pluck="parent")
    return list(dict.fromkeys(a + frappe.get_all("Contact", filters={"company_name": org}, pluck="name")))


def contactos_sem_empresa() -> list[str]:
    com = set(frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "link_doctype": "CRM Organization"},
                             pluck="parent"))
    orgs = set(frappe.get_all("CRM Organization", pluck="name"))
    return [c.name for c in frappe.get_all("Contact", fields=["name", "company_name"])
            if c.name not in com and c.company_name not in orgs]


def garantir_cliente(org, method=None) -> str | None:
    """Gancho de CRM Organization (after_insert/on_update): cria ou actualiza o cliente de vendas ligado."""
    if not _ativo():
        return None
    if isinstance(org, str):
        org = frappe.get_doc("CRM Organization", org)
    particular = bool(org.get("orbit_particular"))
    tipo = "Individual" if particular else "Company"
    nif = _so_digitos(org.get("nipc")) or None
    cliente = _procurar_cliente(org)
    if cliente:
        atual = frappe.db.get_value("Customer", cliente, ["customer_name", "customer_type", "tax_id"], as_dict=True)
        mudar = {}
        if atual.customer_type != tipo:
            mudar["customer_type"] = tipo
        if nif and _so_digitos(atual.tax_id) != nif:
            mudar["tax_id"] = nif
        if org.organization_name and atual.customer_name != org.organization_name:
            mudar["customer_name"] = org.organization_name[:140]
        if mudar:
            frappe.db.set_value("Customer", cliente, mudar)
    else:
        grupo = "Individual" if particular else ("Government" if (nif or "")[:1] == "6" else "Commercial")
        c = frappe.get_doc({"doctype": "Customer", "customer_name": (org.organization_name or org.name)[:140],
                            "customer_type": tipo, "tax_id": nif, "website": org.get("website") or None,
                            "customer_group": grupo if frappe.db.exists("Customer Group", grupo) else None,
                            "territory": org.get("territory") if _existe("Territory", org.get("territory")) else None})
        c.flags.ignore_permissions = True
        c.insert()
        cliente = c.name
    if org.get("customer") != cliente:
        frappe.db.set_value("CRM Organization", org.name, "customer", cliente, update_modified=False)
        org.customer = cliente
    if org.get("address") and _existe("Address", org.address):
        _ligar("Address", org.address, "Customer", cliente)
    for ct in _contactos_da_empresa(org.name):
        _ligar("Contact", ct, "Customer", cliente)
    mudou_morada = bool(getattr(org, "has_value_changed", None)) and not org.is_new() and org.has_value_changed("address")
    acertar_principais(cliente, morada=org.get("address"), forcar_morada=mudou_morada)
    espelho_desk(org)
    return cliente


# ── Morada e contacto principal do cliente de vendas (23-12-2026, Vítor) ─────────────────────────────────────────
# O cliente que nasce do CRM tinha a morada e os contactos ligados mas «Endereço/Contacto principal» vazios — e são
# estes que o ERPNext põe sozinho nos orçamentos, encomendas e faturas. O CRM manda: a morada da empresa é a principal;
# o contacto principal é o marcado como principal, senão o mais antigo ligado. Nunca se troca um principal válido,
# excepto a morada quando a da empresa muda.
def _ligado(dt: str, nome: str, cliente: str) -> bool:
    return bool(nome) and bool(frappe.db.exists("Dynamic Link", {"parenttype": dt, "parent": nome,
                                                                 "link_doctype": "Customer", "link_name": cliente}))


def acertar_principais(cliente: str, morada: str | None = None, forcar_morada: bool = False) -> dict:
    if not _existe("Customer", cliente):
        return {}
    atual = frappe.db.get_value("Customer", cliente, ["customer_primary_address", "customer_primary_contact"], as_dict=True)
    mudar = {}
    if not (morada and _existe("Address", morada) and _ligado("Address", morada, cliente)):
        morada = None
        if not _ligado("Address", atual.customer_primary_address, cliente):
            # sem morada no CRM (ex.: clientes importados do Sage): a melhor já ligada ao cliente
            a = frappe.db.sql("""select a.name from `tabAddress` a join `tabDynamic Link` l on l.parent = a.name
                                 and l.parenttype = 'Address' and l.link_doctype = 'Customer' and l.link_name = %s
                                 where ifnull(a.disabled, 0) = 0
                                 order by a.is_primary_address desc, (a.address_type = 'Billing') desc, a.creation
                                 limit 1""", cliente)
            morada = a[0][0] if a else None
    if morada and (forcar_morada or not _ligado("Address", atual.customer_primary_address, cliente)) \
            and atual.customer_primary_address != morada:
        from frappe.contacts.doctype.address.address import get_address_display
        mudar["customer_primary_address"] = morada
        mudar["primary_address"] = get_address_display(morada)
    if not _ligado("Contact", atual.customer_primary_contact, cliente):
        ligados = frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "link_doctype": "Customer",
                                                         "link_name": cliente}, pluck="parent")
        if ligados:
            c = frappe.get_all("Contact", filters={"name": ["in", ligados]}, fields=["name", "email_id", "mobile_no"],
                               order_by="is_primary_contact desc, creation asc", limit=1)
            if c:
                mudar.update({"customer_primary_contact": c[0].name, "email_id": c[0].email_id,
                              "mobile_no": c[0].mobile_no})
    if mudar:
        frappe.db.set_value("Customer", cliente, mudar, update_modified=False)
    return mudar


def acertar_todos(gravar: bool = False) -> dict:
    """Passagem única pelos clientes que já existem (só preenche o que está vazio ou inválido). Sem gravar = ensaio."""
    feitos, total = [], 0
    da_org = {o.customer: o.address for o in frappe.get_all("CRM Organization", filters={"customer": ["is", "set"]},
                                                             fields=["customer", "address"])}
    for c in frappe.get_all("Customer", pluck="name"):
        total += 1
        if gravar:
            m = acertar_principais(c, morada=da_org.get(c))
        else:
            frappe.db.savepoint("orbit_principais")
            m = acertar_principais(c, morada=da_org.get(c))
            frappe.db.rollback(save_point="orbit_principais")
        if m:
            feitos.append({"cliente": c, **{k: v for k, v in m.items() if k != "primary_address"}})
    if gravar:
        frappe.db.commit()
    return {"clientes": total, "acertados": len(feitos), "lista": feitos}


# ── Desk: cópia automática das empresas («HD Customer») ──────────────────────────────────────────────────────────
def _desk_ativo() -> bool:
    return bool(frappe.db.exists("DocType", "HD Customer")) and frappe.get_meta("HD Customer").has_field("orbit_organizacao")


def espelho_desk(org) -> str | None:
    if not _desk_ativo():
        return None
    if isinstance(org, str):
        org = frappe.get_doc("CRM Organization", org)
    hd = frappe.db.get_value("HD Customer", {"orbit_organizacao": org.name}, "name")
    if not hd:
        nome = (org.organization_name or org.name)[:140]
        existente = frappe.db.get_value("HD Customer", nome, ["name", "orbit_organizacao"], as_dict=True)
        if existente and not existente.orbit_organizacao:
            hd = existente.name   # o mesmo nome (ex.: clientes do Desk ligados às contas do portal): liga-se
            frappe.db.set_value("HD Customer", hd, "orbit_organizacao", org.name, update_modified=False)
        else:
            if existente:
                nome = f"{nome[:120]} ({_so_digitos(org.get('nipc')) or org.name[:16]})"
            d = frappe.get_doc({"doctype": "HD Customer", "customer_name": nome, "orbit_organizacao": org.name,
                                "customer_type": "Individual" if org.get("orbit_particular") else "Company"})
            if d.meta.has_field("erpnext_customer") and org.get("customer"):
                d.erpnext_customer = org.customer
            d.flags.ignore_permissions = True
            d.insert()
            hd = d.name
    elif org.get("customer") and frappe.get_meta("HD Customer").has_field("erpnext_customer"):
        frappe.db.set_value("HD Customer", hd, "erpnext_customer", org.customer, update_modified=False)
    for ct in _contactos_da_empresa(org.name):
        _membro_desk(hd, ct)
    return hd


def _membro_desk(hd: str, contacto: str) -> None:
    if frappe.db.exists("HD Customer Member", {"parent": hd, "parenttype": "HD Customer", "contact_name": contacto}):
        return
    idx = (frappe.db.sql("select max(idx) from `tabHD Customer Member` where parent=%s", hd)[0][0] or 0) + 1
    frappe.get_doc({"doctype": "HD Customer Member", "parenttype": "HD Customer", "parentfield": "contacts",
                    "parent": hd, "contact_name": contacto, "idx": idx}).db_insert()


def contacto_gravado(doc, method=None) -> None:
    """Gancho de Contact (on_update): o contacto de uma empresa fica ligado ao cliente de vendas e ao cliente do Desk."""
    if not _ativo():
        return
    orgs = [l.link_name for l in doc.get("links") or [] if l.link_doctype == "CRM Organization"]
    for o in dict.fromkeys(orgs + [doc.get("company_name")]):
        if not _existe("CRM Organization", o):
            continue
        cliente = frappe.db.get_value("CRM Organization", o, "customer")
        if _existe("Customer", cliente):
            _ligar("Contact", doc.name, "Customer", cliente)
            acertar_principais(cliente)
        if _desk_ativo():
            hd = frappe.db.get_value("HD Customer", {"orbit_organizacao": o}, "name")
            if hd:
                _membro_desk(hd, doc.name)


# ── Particulares ─────────────────────────────────────────────────────────────────────────────────────────────────
def empresa_do_contacto(contacto: str) -> str | None:
    for o in frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "parent": contacto,
                                                     "link_doctype": "CRM Organization"}, pluck="link_name") + \
            [frappe.db.get_value("Contact", contacto, "company_name")]:
        if _existe("CRM Organization", o):
            return o
    return None


def criar_particular(contacto: str, nif: str | None = None, etiqueta: str | None = None, cliente: str | None = None) -> str:
    """A empresa «Particular» de uma pessoa, com os dados dela; liga o contacto, a morada e o cliente que já tenha.
    Com `cliente` (um cliente de vendas particular sem empresa), cria-a mesmo que a pessoa já trabalhe numa empresa."""
    existente = frappe.db.get_value("CRM Organization", {"customer": cliente}, "name") if cliente else empresa_do_contacto(contacto)
    if existente:
        return existente
    c = frappe.get_doc("Contact", contacto)
    if cliente and not nif:
        nif = frappe.db.get_value("Customer", cliente, "tax_id")
    nome = (c.full_name or " ".join(x for x in [c.first_name, c.last_name] if x) or c.name).strip()[:140]
    nif = _so_digitos(nif or c.get("nif")) or None
    if frappe.db.exists("CRM Organization", nome):
        nome = f"{nome[:120]} ({nif or c.name[:16]})"
    cliente = cliente or next((x for x in frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "parent": contacto,
                                                                                    "link_doctype": "Customer"}, pluck="link_name")
                               if _existe("Customer", x) and frappe.db.get_value("Customer", x, "customer_type") == "Individual"
                               and not frappe.db.exists("CRM Organization", {"customer": x})), None)
    meios = [{"tipo": "Email", "valor": e.email_id, "principal": int(bool(e.is_primary))} for e in c.email_ids if e.email_id]
    for p in c.phone_nos:
        if p.phone:
            tipo = "Telemóvel" if re.sub(r"\D", "", p.phone)[-9:][:1] == "9" else "Fixo"
            meios.append({"tipo": tipo, "valor": p.phone, "principal": int(bool(p.is_primary_mobile_no or p.is_primary_phone))})
    marca = next((m.marca for m in (c.get("marcas") or []) if m.marca), None)
    meta = frappe.get_meta("CRM Organization")
    d = {"doctype": "CRM Organization", "organization_name": nome, "orbit_particular": 1}
    for campo, valor in (("nipc", nif), ("customer", cliente), ("marca", marca), ("orbit_meios", meios),
                         ("orbit_responsavel", c.get("orbit_responsavel")), ("orbit_ciclo", c.get("orbit_ciclo")),
                         ("address", c.get("address") if _existe("Address", c.get("address")) else None),
                         ("territory", "Portugal" if _existe("Territory", "Portugal") and (not nif or nif[:1].isdigit()) else None)):
        if valor and meta.has_field(campo):
            d[campo] = valor
    org = frappe.get_doc(d)
    org.flags.ignore_permissions = True
    org.insert()   # o gancho cria ou liga o cliente de vendas e a cópia do Desk
    _ligar("Contact", contacto, "CRM Organization", org.name)
    if not c.get("company_name"):
        frappe.db.set_value("Contact", contacto, "company_name", org.name, update_modified=False)
    if d.get("address"):
        _ligar("Address", d["address"], "CRM Organization", org.name)
    if c.get("orbit_ciclo") and meta.has_field("orbit_ciclo"):
        frappe.db.set_value("CRM Organization", org.name, "orbit_ciclo", c.orbit_ciclo, update_modified=False)
    garantir_cliente(frappe.get_doc("CRM Organization", org.name))   # agora já com o contacto ligado
    if etiqueta:
        from frappe.desk.doctype.tag.tag import add_tag
        add_tag(etiqueta, "CRM Organization", org.name)
    return org.name


def negocio_criado(doc, method=None) -> None:
    """Gancho de CRM Deal (after_insert): um negócio sem empresa fica com a do contacto principal; se o contacto não
    tiver empresa, é um particular e ganha a sua."""
    if not _ativo() or doc.get("organization"):
        return
    contactos = doc.get("contacts") or []
    principal = next((x.contact for x in contactos if x.is_primary), None) or (contactos[0].contact if contactos else None)
    if not principal or not _existe("Contact", principal):
        return
    org = empresa_do_contacto(principal) or criar_particular(principal)
    frappe.db.set_value("CRM Deal", doc.name, "organization", org, update_modified=False)


def particular_sugerido(nif) -> bool:
    """NIF português de pessoa singular (começa por 1, 2 ou 3)."""
    n = _so_digitos(nif)
    return len(n) == 9 and n.isdigit() and n[0] in "123"
