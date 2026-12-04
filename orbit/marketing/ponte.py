"""O que o portal da Stratechna pede a um tenant, pela ponte SSH.

Chega aqui por `/opt/orbit/scripts/marketing.sh <slug> <accao>` (comando
forçado da chave do portal), com o pedido em JSON pelo stdin. Cada função
recebe esse dicionário e devolve outro, que vai de volta ao portal.

O que entra é entrada, não instrução: só se aceitam as chaves escritas aqui,
com o tipo esperado. Uma chave desconhecida é ignorada, não gravada.

  definicoes  a marca (da identidade no portal) e o que o plano inclui
  opcoes      segmentos e assuntos que existem, para o portal escolher
  campanha    uma campanha proposta pela IA e já aprovada pela Stratechna;
              entra em «Para aprovação», à espera do cliente
  resultados  o estado e os números das campanhas, para os relatórios
  preparar    F1c (03-12-2026): uma proposta da IA nasce aqui «Em preparação», para a Stratechna a paginar no
              editor; previsualizar / cancelar_preparacao seguem-na pela referência do portal, e `campanha`
              promove-a quando o cliente aprova no portal (docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md §12)
"""

import json

import frappe
from frappe.utils import cint, get_datetime

from orbit.marketing import destinatarios, listas, modelos, preparacao

_DEFINICOES = {
    "marca_nome": str, "logo_url": str, "cor_primaria": str, "cor_acento": str,
    "fonte_titulos": str, "fonte_texto": str, "legal_texto": str,
    "redes": dict, "contactos": dict, "marcas": list,
    "plano_nome": str, "plano_contactos": int, "plano_campanhas_mes": int,
    "plano_automacoes": str, "intervalo_minimo_dias": int,
    "plano_envios_mes": int, "responder_para": str,
}

_BLOCO = ("tipo", "rotulo", "titulo", "subtitulo", "texto", "botao_texto", "url", "imagem", "imagem_2", "imagem_3",
          "alinhar", "fundo", "cor_botao", "colunas", "maximo", "posicao", "margens",
          # F2 (04-12-2026): estilo por bloco e os blocos novos
          "variante", "espaco_cima", "espaco_baixo", "esconder_em", "titulo_2", "texto_2", "botao_texto_2", "url_2",
          "ligacoes",
          # F1b (03-12-2026): o portal pode mandar a regra dos produtos em vez da montra fixa
          "produtos_fonte", "produtos_categoria", "produtos_ids")
_TIPOS_DE_BLOCO = ('Título', 'Texto', 'Botão', 'Imagem', 'Imagem com título', 'Imagem e texto', 'Faixa de destaque', 'Faixa de chamada', 'Produtos', 'Produto em destaque', 'Vantagens em colunas', 'Números', 'Lista de artigos', 'Evento', 'Testemunho', 'Galeria', 'Cupão', 'Assinatura', 'Separador', 'Espaço',
                   'Dois botões', 'Duas colunas', 'Vídeo', 'Redes sociais', 'Cabeçalho', 'Rodapé')
_CAMPANHA = ("rotulo", "titulo", "modelo", "linha_assunto", "pre_cabecalho", "titulo_email", "subtitulo",
             "texto", "cta_texto", "cta_url", "imagem_topo", "destaque_texto", "destaque_subtexto",
             "evento_data", "evento_hora", "evento_local", "assinatura", "agendar_para", "marca",
             # 03-12-2026: nas propostas do portal é o portal que escolhe a caixa de envio
             "remetente",
             # 03-12-2026: o site da campanha (stratechna.com nos serviços, stratechna.pt nos produtos)
             "dominio")


def definicoes(pedido: dict) -> dict:
    d = frappe.get_single("Definicoes de Marketing")
    mudou = []
    for chave, tipo in _DEFINICOES.items():
        if chave not in pedido:
            continue
        v = pedido[chave]
        if tipo is dict:
            v = json.dumps(v if isinstance(v, dict) else {}, ensure_ascii=False)
        elif tipo is list:
            v = json.dumps(v if isinstance(v, list) else [], ensure_ascii=False)
        elif tipo is int:
            v = max(0, cint(v))
        else:
            v = str(v or "")[:2000] or None
        if d.get(chave) != v:
            d.set(chave, v)
            mudou.append(chave)
    if mudou:
        d.flags.ignore_permissions = True
        d.save()
    # 03-12-2026: o portal deixa de adivinhar a simulação pela configuração
    # dele — quem envia é o Orbit, por isso é o Orbit que diz se sai de facto.
    from orbit.marketing import envio
    falta = envio.falta_para_enviar(d)
    return {"ok": True, "mudou": mudou,
            "envio": {"modo": d.modo or "Simular", "simula": envio.simula(d), "falta": falta}}


def opcoes(pedido: dict) -> dict:
    base = destinatarios.contactaveis()
    if pedido.get("segmentos"):
        # 03-12-2026: «Destinatários agora» de uma campanha do portal — a mesma
        # conta que o envio faz (assunto, marca, união dos segmentos, sem repetidos).
        segs = [str(s) for s in pedido["segmentos"] if frappe.db.exists("Segmento de Marketing", str(s))]
        b = destinatarios.contactaveis(str(pedido.get("assunto") or "") or None,
                                       str(pedido.get("marca") or "") or None)
        quem = {r["email"] for s in segs for r in destinatarios.do_segmento(s, b)}
        if not pedido.get("marca") and len(destinatarios.marcas_da_conta()) > 1:
            quem = set()
        return {"ok": True, "destinatarios": len(quem),
                "por_segmento": {s: len(destinatarios.do_segmento(s, b)) for s in segs}}
    return {
        "ok": True,
        "contactaveis": len(base),
        "segmentos": [{"nome": s, "contactaveis": len(destinatarios.do_segmento(s, base))}
                      for s in frappe.get_all("Segmento de Marketing", pluck="name", order_by="name")],
        "assuntos": frappe.get_all("Assunto de Marketing", pluck="name", order_by="name"),
        "modelos": [m["nome"] for m in modelos.MODELOS.values()],
        # 29-11-2026: as listas por marca e público, para o portal escolher a de cada proposta
        "listas": listas.para_portal(),
        "marcas": destinatarios.marcas_da_conta(),
    }


def campanha(pedido: dict) -> dict:
    ref = str(pedido.get("portal_ref") or "").strip()
    if not ref:
        return {"ok": False, "erro": "falta a referência do portal"}
    existente = frappe.db.get_value("Campanha de Marketing", {"portal_ref": ref}, ["name", "estado"], as_dict=True)
    if existente and existente.estado == preparacao.ESTADO:
        return _promover(existente.name, pedido)
    if existente:
        # Repetir o pedido (um corte de rede a meio) não cria outra campanha.
        return {"ok": True, "nome": existente.name, "estado": existente.estado, "repetido": True}

    segmentos = [s for s in pedido.get("segmentos") or [] if frappe.db.exists("Segmento de Marketing", s)]
    if not segmentos:
        return {"ok": False, "erro": "nenhum dos segmentos indicados existe neste tenant"}
    assunto = pedido.get("assunto")
    if assunto and not frappe.db.exists("Assunto de Marketing", assunto):
        return {"ok": False, "erro": f"o assunto «{assunto}» não existe neste tenant"}
    if pedido.get("modelo") not in modelos.POR_NOME:
        return {"ok": False, "erro": "modelo desconhecido"}

    valores = {k: pedido.get(k) for k in _CAMPANHA if pedido.get(k) not in (None, "")}
    if valores.get("agendar_para"):
        valores["agendar_para"] = get_datetime(valores["agendar_para"])
    doc = frappe.get_doc({
        "doctype": "Campanha de Marketing", **valores, "portal_ref": ref,
        "assunto_marketing": assunto or None,
        "segmentos": [{"segmento": s} for s in segmentos],
        "itens": [{k: i.get(k) for k in ("titulo", "texto", "url", "imagem")}
                  for i in (pedido.get("itens") or [])[:6] if isinstance(i, dict) and i.get("titulo")],
        "produtos": [{k: p.get(k) for k in ("nome", "preco", "preco_antigo", "etiqueta", "url", "imagem", "descricao")}
                     for p in (pedido.get("produtos") or [])[:6] if isinstance(p, dict) and p.get("nome")],
        # Os blocos montados no editor do portal chegam como estão: a campanha
        # sai como o cliente a aprovou lá.
        "blocos": [{k: b.get(k) for k in _BLOCO if b.get(k) not in (None, "")}
                   for b in (pedido.get("blocos") or [])[:40] if isinstance(b, dict) and b.get("tipo") in _TIPOS_DE_BLOCO],
    })
    doc.flags.do_portal = True
    cliente = str(pedido.get("aprovada_pelo_cliente") or "").strip()[:140]
    doc.flags.aprovada_no_portal = bool(cliente)
    doc.insert(ignore_permissions=True)
    quem = str(pedido.get("aprovada_por") or "a Stratechna")[:140]
    if cliente:
        doc.add_comment("Comment", f"Proposta pela Stratechna, revista por {quem} e aprovada no portal por "
                                   f"{cliente} em {pedido.get('aprovada_pelo_cliente_em') or '—'}.")
    else:
        doc.add_comment("Comment", f"Proposta pela Stratechna no portal e revista por {quem}. "
                                   "Falta a sua aprovação para sair.")
    return {"ok": True, "nome": doc.name, "estado": doc.estado}


# ── F1c: propostas em preparação no editor ───────────────────────────────────────────────────────

# Os blocos que levam texto que a IA escreve; numa reescrita é só isto que muda (a paginação e os blocos de
# produtos, imagens e arrumação ficam como a Stratechna os deixou).
_TEXTO_DO_BLOCO = {
    "Título": ("rotulo", "titulo", "subtitulo"),
    "Texto": ("texto",),
    "Botão": ("botao_texto", "url"),
    "Imagem com título": ("rotulo", "titulo", "subtitulo", "botao_texto", "url"),
    "Faixa de destaque": ("titulo", "subtitulo"),
    "Faixa de chamada": ("titulo", "texto", "botao_texto", "url"),
    "Duas colunas": ("titulo", "texto", "botao_texto", "url", "titulo_2", "texto_2", "botao_texto_2", "url_2"),
    "Dois botões": ("botao_texto", "url", "botao_texto_2", "url_2"),
    "Vídeo": ("titulo", "url"),
    "Assinatura": ("texto",),
}


def _endereco() -> str:
    """O endereço por onde a equipa entra neste Orbit: o `host_name` do site, senão o nome-atalho que aponta para
    ele (orbit.stratechna.com → stratechna.orbit.stratechna.com), senão o próprio site. Sempre https: pela ponte
    não há pedido, e o get_url dava http e o nome interno (outra sessão, outra entrada)."""
    import os
    if frappe.conf.get("host_name"):
        return frappe.conf.host_name.rstrip("/")
    pasta = frappe.local.sites_path
    real = os.path.realpath(os.path.join(pasta, frappe.local.site))
    for nome in sorted(os.listdir(pasta)):
        caminho = os.path.join(pasta, nome)
        if nome != frappe.local.site and os.path.islink(caminho) and os.path.realpath(caminho) == real:
            return f"https://{nome}"
    return f"https://{frappe.local.site}"


def _url_do_editor(nome: str) -> str:
    from urllib.parse import quote
    return f"{_endereco()}/orbit?app=marketing#/erp/{quote('Campanha de Marketing')}/{quote(nome)}"


def _conteudo_do_pedido(pedido: dict) -> dict:
    """O pedido do portal na forma que os modelos usam (para montar os blocos)."""
    return {"rotulo": pedido.get("rotulo"), "titulo": pedido.get("titulo_email"), "subtitulo": pedido.get("subtitulo"),
            "paragrafos": [p.strip() for p in str(pedido.get("texto") or "").split("\n\n") if p.strip()],
            "cta_texto": pedido.get("cta_texto"), "cta_url": pedido.get("cta_url"),
            "imagem_topo": pedido.get("imagem_topo"),
            "destaque": {"texto": pedido.get("destaque_texto"), "subtexto": pedido.get("destaque_subtexto")}
            if pedido.get("destaque_texto") else {},
            "assinatura": pedido.get("assinatura"), "produtos": pedido.get("produtos") or []}


def _blocos_novos(pedido: dict) -> list:
    """Os blocos do pedido, ou — sem blocos — a sequência do modelo cheia com o texto (o ponto de partida do editor)."""
    blocos = [{k: b.get(k) for k in _BLOCO if b.get(k) not in (None, "")}
              for b in (pedido.get("blocos") or [])[:40] if isinstance(b, dict) and b.get("tipo") in _TIPOS_DE_BLOCO]
    if blocos:
        return blocos
    chave = modelos.POR_NOME.get(pedido.get("modelo"), "relacao")
    return modelos.blocos_do_modelo(chave, _conteudo_do_pedido(pedido))


def encher(existentes: list, novos: list) -> list:
    """O texto dos blocos novos por cima dos que existem, pela ordem dentro de cada tipo: o 1.º «Título» novo vai
    para o 1.º «Título» que existe, e assim por diante. O que não tem par fica como estava."""
    por_tipo = {}
    for b in novos:
        por_tipo.setdefault(b.get("tipo"), []).append(b)
    usados = {}
    saida = []
    for b in existentes:
        b = dict(b)
        campos = _TEXTO_DO_BLOCO.get(b.get("tipo"))
        if campos:
            i = usados.get(b["tipo"], 0)
            par = (por_tipo.get(b["tipo"]) or [])[i:i + 1]
            if par:
                usados[b["tipo"]] = i + 1
                for k in campos:
                    if par[0].get(k) not in (None, ""):
                        b[k] = par[0][k]
        saida.append(b)
    return saida


def _segmentos(pedido: dict) -> list:
    return [s for s in pedido.get("segmentos") or [] if frappe.db.exists("Segmento de Marketing", s)]


def preparar(pedido: dict) -> dict:
    """Cria (ou, com `substituir`, reescreve) a proposta «Em preparação». Num tenant sem o editor ligado não faz
    nada e diz `sem_editor` — o portal segue então o caminho de sempre."""
    from orbit.marketing import editor
    if not editor.ligado():
        return {"ok": False, "sem_editor": True, "erro": "o editor de newsletters não está ligado neste Orbit"}
    ref = str(pedido.get("portal_ref") or "").strip()
    if not ref:
        return {"ok": False, "erro": "falta a referência do portal"}
    if pedido.get("modelo") not in modelos.POR_NOME:
        return {"ok": False, "erro": "modelo desconhecido"}
    assunto = pedido.get("assunto")
    if assunto and not frappe.db.exists("Assunto de Marketing", assunto):
        assunto = None
    valores = {k: pedido.get(k) for k in _CAMPANHA if pedido.get(k) not in (None, "")}
    if valores.get("agendar_para"):
        valores["agendar_para"] = get_datetime(valores["agendar_para"])
    itens = [{k: i.get(k) for k in ("titulo", "texto", "url", "imagem")}
             for i in (pedido.get("itens") or [])[:6] if isinstance(i, dict) and i.get("titulo")]
    produtos = [{k: p.get(k) for k in ("nome", "preco", "preco_antigo", "etiqueta", "url", "imagem", "descricao")}
                for p in (pedido.get("produtos") or [])[:6] if isinstance(p, dict) and p.get("nome")]

    nome = frappe.db.get_value("Campanha de Marketing", {"portal_ref": ref})
    if nome:
        doc = frappe.get_doc("Campanha de Marketing", nome)
        if doc.estado != preparacao.ESTADO or not pedido.get("substituir"):
            return {"ok": True, "nome": doc.name, "estado": doc.estado, "url": _url_do_editor(doc.name), "repetido": True}
        # «Pedir alterações» no portal: o texto novo entra nos blocos que já existem.
        doc.update({k: v for k, v in valores.items() if k not in ("marca", "agendar_para", "remetente")})
        doc.set("itens", itens)
        if produtos:
            doc.set("produtos", produtos)
        novos = _blocos_novos(pedido)
        fora = {"name", "creation", "modified", "modified_by", "owner", "parent", "parenttype", "parentfield",
                "docstatus", "doctype", "idx"}
        antes = [{k: v for k, v in b.as_dict().items() if k not in fora and not k.startswith("_") and v not in (None, "")}
                 for b in doc.blocos]
        doc.set("blocos", encher(antes, novos) if antes else novos)
        doc.flags.ignore_permissions = True
        doc.save()
        doc.add_comment("Comment", "Texto reescrito pela IA no portal, a pedido: entrou nos blocos que já existiam.")
        return {"ok": True, "nome": doc.name, "estado": doc.estado, "url": _url_do_editor(doc.name)}

    doc = frappe.get_doc({
        "doctype": "Campanha de Marketing", **valores, "portal_ref": ref, "assunto_marketing": assunto,
        "segmentos": [{"segmento": s} for s in _segmentos(pedido)], "itens": itens, "produtos": produtos,
        "blocos": _blocos_novos(pedido),
    })
    doc.flags.em_preparacao = True
    doc.insert(ignore_permissions=True)
    doc.add_comment("Comment", "Proposta escrita pela IA no portal. Em preparação pela Stratechna: o cliente ainda "
                               "não a vê. A aprovação (nossa e do cliente) faz-se no portal.")
    return {"ok": True, "nome": doc.name, "estado": doc.estado, "url": _url_do_editor(doc.name)}


def _promover(nome: str, pedido: dict) -> dict:
    """A entrega de uma proposta que já estava cá «Em preparação»: o conteúdo fica o que a Stratechna paginou; do
    portal chegam os segmentos, a data, o remetente e a aprovação."""
    doc = frappe.get_doc("Campanha de Marketing", nome)
    segmentos = _segmentos(pedido)
    if not segmentos:
        return {"ok": False, "erro": "nenhum dos segmentos indicados existe neste tenant"}
    doc.set("segmentos", [{"segmento": s} for s in segmentos])
    assunto = pedido.get("assunto")
    if assunto and frappe.db.exists("Assunto de Marketing", assunto):
        doc.assunto_marketing = assunto
    for k in ("agendar_para", "remetente", "marca", "titulo"):
        if pedido.get(k) not in (None, ""):
            doc.set(k, get_datetime(pedido[k]) if k == "agendar_para" else pedido[k])
    cliente = str(pedido.get("aprovada_pelo_cliente") or "").strip()[:140]
    quem = str(pedido.get("aprovada_por") or "a Stratechna")[:140]
    avisos = []
    if cliente:
        from orbit.marketing import loja_produtos
        avisos = loja_produtos.fixar(doc)
    doc.flags.ignore_permissions = True
    doc._mudar((preparacao.ESTADO,), "Aprovada" if cliente else "Para aprovação")
    if cliente:
        doc.add_comment("Comment", f"Preparada pela Stratechna, revista por {quem} e aprovada no portal por "
                                   f"{cliente} em {pedido.get('aprovada_pelo_cliente_em') or '—'}.")
    else:
        doc.add_comment("Comment", f"Preparada pela Stratechna e revista por {quem}. Falta a sua aprovação para sair.")
    for a in avisos:
        doc.add_comment("Comment", a)
    return {"ok": True, "nome": doc.name, "estado": doc.estado}


def _da_referencia(pedido: dict):
    ref = str(pedido.get("portal_ref") or "").strip()
    nome = frappe.db.get_value("Campanha de Marketing", {"portal_ref": ref}) if ref else None
    return frappe.get_doc("Campanha de Marketing", nome) if nome else None


def previsualizar(pedido: dict) -> dict:
    """O email como sai (com um destinatário de exemplo), para o portal o mostrar ao admin e ao cliente."""
    doc = _da_referencia(pedido)
    if not doc:
        return {"ok": False, "erro": "essa proposta não está neste Orbit"}
    from orbit.marketing import mensagem
    m = mensagem.compor(doc, {"nome": str(pedido.get("nome") or "Maria"), "mkt_base_legal": "consentimento"})
    return {"ok": True, "nome": doc.name, "estado": doc.estado, "url": _url_do_editor(doc.name),
            "assunto": m["assunto"], "linha_assunto": doc.linha_assunto, "pre_cabecalho": doc.pre_cabecalho,
            "html": m["html"], "blocos": len(doc.blocos or []), "modificada": str(doc.modified)}


def cancelar_preparacao(pedido: dict) -> dict:
    """A proposta cancelada no portal: cancela-se cá também (só enquanto ainda não saiu)."""
    doc = _da_referencia(pedido)
    if not doc:
        return {"ok": True, "nada": True}
    if doc.estado in ("Enviada", "Cancelada", "A enviar"):
        return {"ok": True, "nome": doc.name, "estado": doc.estado}
    doc.flags.ignore_permissions = True
    doc.cancelar()
    doc.add_comment("Comment", "Cancelada no portal pela Stratechna.")
    return {"ok": True, "nome": doc.name, "estado": "Cancelada"}


def resultados(pedido: dict) -> dict:
    filtros = {}
    if pedido.get("desde"):
        filtros["modified"] = (">=", get_datetime(pedido["desde"]))
    campos = ["name", "titulo", "estado", "origem", "portal_ref", "agendar_para", "enviada_em",
              "destinatarios", "enviados", "aberturas", "cliques", "saidas", "falhas", "simulada",
              "aprovada_por", "aprovada_em", "modified"]
    from orbit.marketing import volume
    # As que estão em preparação ainda são trabalho da Stratechna: o portal segue-as pela própria proposta.
    filtros["estado"] = ("!=", preparacao.ESTADO)
    campanhas = frappe.get_all("Campanha de Marketing", filters=filtros, fields=campos,
                               order_by="modified desc", limit=500)
    # E7 das estatísticas (03-12-2026): as taxas novas — sobre os entregues, sem as aberturas automáticas — e as
    # ligações mais clicadas, para o ecrã do portal e para o RT-EMAIL. Os contadores antigos ficam como estavam.
    from orbit.marketing import estatisticas, receita
    # E6 no portal (04-12-2026): a receita atribuída de cada campanha (encomendas das lojas ligadas, sem IVA).
    ligadas = receita._lojas_ligadas() if receita._existe() else False
    por_campanha = receita.por_origem("mkt_campanha") if ligadas else {}
    for c in campanhas:
        if c.estado in ("A enviar", "Enviada", "Pausada"):
            try:
                c["estatisticas"] = {**estatisticas.resumo(c.name),
                                     "ligacoes": estatisticas.ligacoes(c.name)[:5]}
                if ligadas:
                    c["estatisticas"]["receita"] = por_campanha.get(c.name, {"encomendas": 0, "valor": 0.0})
            except Exception:
                frappe.log_error(title=f"Marketing: estatísticas de {c.name} para o portal")
    return {"ok": True, "volume": volume.estado(), "campanhas": campanhas}


def relay(pedido: dict) -> dict:
    """A conta de envio pelo relay, criada ou actualizada pelo portal. A
    palavra-passe chega pelo stdin da ponte e fica no campo cifrado do Frappe;
    nunca vai à linha de comandos nem ao registo."""
    email = str(pedido.get("email_id") or "").strip().lower()
    if "@" not in email or not pedido.get("smtp_server") or not pedido.get("login"):
        return {"ok": False, "erro": "faltam o remetente, o servidor ou o utilizador do relay"}
    # 03-12-2026: uma conta por remetente (marketing@arnox.pt, marketing@shopinox.eu…). O Frappe escolhe a
    # conta de saída pelo endereço do remetente, por isso cada marca precisa da sua. A primeira é a
    # «Marketing (relay)» das Definições; as outras levam o endereço no nome.
    nome = frappe.db.get_value("Email Account", {"email_id": email, "email_account_name": ("like", "Marketing (relay)%")})
    if not nome:
        nome = ("Marketing (relay)" if not frappe.db.exists("Email Account", "Marketing (relay)")
                else f"Marketing (relay) · {email}")
    doc = frappe.get_doc("Email Account", nome) if frappe.db.exists("Email Account", nome) else \
        frappe.new_doc("Email Account")
    doc.update({"email_account_name": nome, "email_id": email, "enable_outgoing": 1, "enable_incoming": 0,
                "smtp_server": pedido["smtp_server"], "smtp_port": str(cint(pedido.get("smtp_port") or 587)),
                "use_tls": 1, "login_id_is_different": 1, "login_id": pedido["login"],
                "always_use_account_email_id_as_sender": 1,
                "always_use_account_name_as_sender_name": 0, "default_outgoing": 0,
                "send_unsubscribe_message": 0, "track_email_status": 0})
    if pedido.get("password"):
        doc.password = pedido["password"]
        doc.awaiting_password = 0
    doc.flags.ignore_permissions = True
    # Validar a ligação SMTP ao gravar não serve aqui: o relay só aceita
    # o remetente depois de o domínio estar verificado, e isso é assíncrono.
    doc.flags.ignore_validate = bool(pedido.get("sem_validar"))
    doc.save() if not doc.is_new() else doc.insert()
    d = frappe.get_single("Definicoes de Marketing")
    # A das Definições (a de recurso) só se troca se ainda não houver nenhuma ou se o portal o pedir.
    if not d.email_account or pedido.get("principal"):
        d.email_account = doc.name
    if pedido.get("conjunto_configuracao"):
        d.conjunto_configuracao = str(pedido["conjunto_configuracao"])[:140]
    d.flags.ignore_permissions = True
    d.save()
    return {"ok": True, "conta": doc.name}


def _quando(v):
    """A hora do SES (ISO 8601 em UTC) na hora local do site, sem fuso, como o Frappe guarda."""
    if not v:
        return None
    try:
        from datetime import datetime
        from frappe.utils import convert_utc_to_system_timezone
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return convert_utc_to_system_timezone(d.replace(tzinfo=None)).replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        return None


def _entrega(e: dict) -> str:
    """Entrega ou atraso de UMA mensagem (E2): fica um «Evento de Marketing»; a entrega marca o envio."""
    from orbit.marketing import eventos
    t = str(e.get("token") or "")
    nome = frappe.db.get_value("Envio de Marketing", {"token": t}, "name") if t and len(t) == 32 else None
    if not nome:
        return "sem envio"
    tipo = "Entrega" if e.get("tipo") == "entrega" else "Atraso"
    quando = _quando(e.get("quando"))
    if frappe.db.exists("Evento de Marketing", {"envio": nome, "tipo": tipo}):
        return "repetido"          # o SNS entrega «pelo menos uma vez»
    envio = frappe.get_doc("Envio de Marketing", nome)
    eventos.registar(envio, tipo, automatico_=False, detalhe_ua=False, quando=quando)
    if tipo == "Entrega" and not envio.get("entregue_em"):
        frappe.db.set_value("Envio de Marketing", nome, "entregue_em", quando or frappe.utils.now_datetime(),
                            update_modified=False)
    return "ok"


def evento(pedido: dict) -> dict:
    """Uma devolução definitiva ou uma queixa, vinda do relay pelo portal. Desde a E2 também entregas e atrasos,
    um a um («entrega»/«atraso») ou em lote («lote», com `eventos`: [{tipo, token, quando}])."""
    from frappe.utils import now_datetime
    tipo = pedido.get("tipo")
    if tipo == "lote":
        r = {}
        for e in (pedido.get("eventos") or [])[:2000]:
            if e.get("tipo") in ("entrega", "atraso"):
                k = _entrega(e)
                r[k] = r.get(k, 0) + 1
        frappe.db.commit()
        return {"ok": True, "resultado": r}
    if tipo in ("entrega", "atraso"):
        k = _entrega(pedido)
        frappe.db.commit()
        return {"ok": True, "resultado": {k: 1}}
    if tipo not in ("devolvido", "queixa"):
        return {"ok": False, "erro": "tipo de evento desconhecido"}
    t = str(pedido.get("token") or "")
    envio = frappe.db.get_value("Envio de Marketing", {"token": t}, ["name", "campanha", "email"], as_dict=True) if t else None
    emails = {str(e).strip().lower() for e in pedido.get("emails") or [] if "@" in str(e)}
    if envio:
        emails.add(envio.email.lower())
        frappe.db.set_value("Envio de Marketing", envio.name, {
            "estado": "Devolvido" if tipo == "devolvido" else "Queixa",
            "erro": str(pedido.get("detalhe") or "")[:300]}, update_modified=False)
        from orbit.marketing import eventos
        eventos.registar(frappe.get_doc("Envio de Marketing", envio.name),
                         "Devolução" if tipo == "devolvido" else "Queixa", automatico_=False, detalhe_ua=False,
                         quando=_quando(pedido.get("quando")))
    for email in emails:
        if not frappe.db.exists("Supressao de Marketing", email):
            frappe.get_doc({"doctype": "Supressao de Marketing", "email": email,
                            "motivo": "Devolvido" if tipo == "devolvido" else "Queixa",
                            "detalhe": str(pedido.get("detalhe") or "")[:500],
                            "campanha": envio.campanha if envio else None,
                            "data": now_datetime()}).insert(ignore_permissions=True)
        if tipo == "queixa":
            # Uma queixa é também uma saída: o CRM passa a dizê-lo.
            if not frappe.db.exists("Email Unsubscribe", {"email": email, "global_unsubscribe": 1}):
                frappe.get_doc({"doctype": "Email Unsubscribe", "email": email,
                                "global_unsubscribe": 1}).insert(ignore_permissions=True)
            for nome in frappe.get_all("Contact Email", filters={"email_id": email}, pluck="parent"):
                frappe.db.set_value("Contact", nome, {"mkt_estado": "Retirou", "unsubscribed": 1})
            for nome in frappe.get_all("CRM Lead", filters={"email": email}, pluck="name") \
                    if frappe.db.exists("DocType", "CRM Lead") else []:
                frappe.db.set_value("CRM Lead", nome, "mkt_estado", "Retirou")
    return {"ok": True, "suprimidos": sorted(emails), "envio": envio.name if envio else None}


def resumo_mes(pedido: dict) -> dict:
    """O mês de um tenant, para o relatório mensal do portal: cada campanha e
    cada automação com os números DO MÊS (contados pelos envios criados nele),
    e o movimento da lista."""
    from frappe.utils import get_first_day, get_last_day
    from orbit.marketing import destinatarios, volume
    ini = get_first_day(pedido.get("mes") or frappe.utils.nowdate())
    fim = get_last_day(ini)
    filtro = (">=", ini), ("<=", f"{fim} 23:59:59")
    def _numeros(chave, nome):
        r = frappe.db.sql(f"""SELECT COUNT(*) AS destinatarios,
                SUM(estado = 'Enviado') AS enviados, SUM(estado = 'Simulado') AS simulados,
                SUM(aberto_em IS NOT NULL) AS aberturas, SUM(clicado_em IS NOT NULL) AS cliques,
                SUM(saiu_em IS NOT NULL) AS saidas, SUM(estado IN ('Devolvido', 'Queixa', 'Falhou')) AS falhas,
                SUM(entregue_em IS NOT NULL) AS entregues, SUM(estado = 'Devolvido') AS devolvidos,
                SUM(estado = 'Queixa') AS queixas
            FROM `tabEnvio de Marketing` WHERE {chave} = %s AND creation BETWEEN %s AND %s""",
            (nome, ini, f"{fim} 23:59:59"), as_dict=True)[0]
        return {k: cint(v) for k, v in r.items()}
    # E6 no portal (04-12-2026): receita atribuída pelas encomendas FEITAS no mês (sem IVA, lojas ligadas).
    from frappe.utils import add_days
    from orbit.marketing import receita
    ligadas = receita._existe() and receita._lojas_ligadas()
    seguinte = add_days(fim, 1)
    rc = receita.por_origem("mkt_campanha", ini, seguinte) if ligadas else {}
    ra = receita.por_origem("mkt_automacao", ini, seguinte) if ligadas else {}
    vazio = {"encomendas": 0, "valor": 0.0}
    campanhas = []
    for c in frappe.get_all("Campanha de Marketing", filters={"estado": ("in", ["A enviar", "Enviada", "Pausada"])},
                            fields=["name", "titulo", "origem", "portal_ref", "modelo", "linha_assunto", "enviada_em"]):
        n = _numeros("campanha", c.name)
        if n["destinatarios"] or c.name in rc:
            campanhas.append({**c, **n, **({"receita": rc.get(c.name, vazio)} if ligadas else {})})
    automacoes = []
    for a in frappe.get_all("Automacao de Marketing", fields=["name", "tipo", "estado"]):
        n = _numeros("automacao", a.name)
        if n["destinatarios"] or a.estado == "Activa" or a.name in ra:
            automacoes.append({**a, **n, **({"receita": ra.get(a.name, vazio)} if ligadas else {})})
    return {"ok": True, "mes": str(ini), "campanhas": campanhas, "automacoes": automacoes,
            "receita": ({**receita.periodo(ini, seguinte), "lojas_ligadas": True} if ligadas else None),
            "lista": {"contactaveis": len(destinatarios.contactaveis()),
                      "suprimidos_no_mes": frappe.db.count("Supressao de Marketing", {"data": ("between", [ini, fim])}),
                      "sairam_no_mes": frappe.db.count("Email Unsubscribe", {"creation": ("between", [ini, f"{fim} 23:59:59"])})},
            "volume": volume.estado() if str(ini) == str(get_first_day(frappe.utils.nowdate())) else None}


ACCOES = {"resumo_mes": resumo_mes, "definicoes": definicoes, "opcoes": opcoes, "campanha": campanha, "resultados": resultados,
          "relay": relay, "evento": evento,
          "preparar": preparar, "previsualizar": previsualizar, "cancelar": cancelar_preparacao}
