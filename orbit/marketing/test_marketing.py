"""Testes do módulo Marketing. Correm no GitHub (workflow «Testes do Orbit»),
num site novo, sem tocar em nenhum tenant."""

import re

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from orbit.marketing import consentimento, destinatarios, envio, mensagem, modelos, publico


def _contacto(email, estado="Pode receber", base="consentimento", assuntos=None, nome="Ana"):
    existente = frappe.db.get_value("Contact Email", {"email_id": email}, "parent")
    if existente:
        return frappe.get_doc("Contact", existente)
    return frappe.get_doc({"doctype": "Contact", "first_name": nome,
                           "email_ids": [{"email_id": email, "is_primary": 1}],
                           "mkt_estado": estado, "mkt_base_legal": base if estado == "Pode receber" else None,
                           "mkt_assuntos": assuntos}).insert(ignore_permissions=True)


def _passado():
    return str(add_to_date(now_datetime(), minutes=-1))


class TestMarketing(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        consentimento.garantir()
        frappe.clear_cache(doctype="Contact")
        for nome in ("Novidades", "Promoções"):
            if not frappe.db.exists("Assunto de Marketing", nome):
                frappe.get_doc({"doctype": "Assunto de Marketing", "nome": nome}).insert()
        _contacto("pode@exemplo.invalid", assuntos="Promoções, Novidades")
        _contacto("pode2@exemplo.invalid", assuntos="Novidades", nome="Rui")
        _contacto("semregisto@exemplo.invalid", estado="Sem registo")
        _contacto("retirou@exemplo.invalid", estado="Retirou")
        if not frappe.db.exists("Segmento de Marketing", "Todos"):
            frappe.get_doc({"doctype": "Segmento de Marketing", "nome": "Todos"}).insert()
        if not frappe.db.exists("Segmento de Marketing", "Promoções"):
            frappe.get_doc({"doctype": "Segmento de Marketing", "nome": "Promoções",
                            "regras": [{"regra": "Assunto de interesse", "valor": "Promoções"}]}).insert()
        frappe.db.commit()

    def setUp(self):
        frappe.set_user("Administrator")

    def _campanha(self, **kw):
        return frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Teste", "modelo": "Novidades",
                               "linha_assunto": "Olá {{nome}}", "texto": "{{nome}}, isto é um teste.",
                               "cta_texto": "Ver", "cta_url": "https://exemplo.invalid/a",
                               "segmentos": [{"segmento": "Todos"}], **kw}).insert()

    def _sair(self, c):
        c.submeter()
        c.aprovar()
        c.agendar(_passado())
        envio.processar()

    def test_ab_do_assunto(self):
        """E8 (04-12-2026): parte da lista recebe A ou B, o resto espera; o vencedor solta-os."""
        from orbit.marketing import ab
        extra = [_contacto(f"ab{i}@exemplo.invalid", assuntos="Novidades", nome=f"AB{i}").name for i in range(4)]
        self.addCleanup(lambda: [frappe.delete_doc("Contact", n, force=True, ignore_permissions=True) for n in extra])
        with self.assertRaises(frappe.ValidationError):
            self._campanha(ab_activo=1, ab_assunto_b="Outro", melhor_hora=1)
        c = self._campanha(ab_activo=1, ab_assunto_b="Assunto B {{nome}}", ab_percentagem=50, ab_horas=2)
        minimo = ab.MINIMO_LISTA
        ab.MINIMO_LISTA = 2
        try:
            self._sair(c)
        finally:
            ab.MINIMO_LISTA = minimo
        c.reload()
        self.assertEqual(c.ab_estado, "A testar")
        envios = frappe.get_all("Envio de Marketing", filters={"campanha": c.name}, fields=["name", "estado", "variante"])
        n = len(envios)
        self.assertGreaterEqual(n, 4)
        testados = [e for e in envios if e.variante]
        self.assertEqual(sorted(e.variante for e in testados).count("A"), sorted(e.variante for e in testados).count("B"))
        self.assertTrue(all(e.estado == "Em espera" for e in envios if not e.variante))
        self.assertTrue(any(e.estado == "Em espera" for e in envios))
        for _ in range(3):                               # a parte do teste acaba de sair; começa a espera
            envio.processar()
        c.reload()
        self.assertTrue(c.ab_decidir_em)
        self.assertEqual(c.estado, "A enviar")
        self.assertTrue(frappe.db.count("Envio de Marketing", {"campanha": c.name, "estado": "Em espera"}))
        b = next(e for e in testados if e.variante == "B")
        frappe.db.set_value("Envio de Marketing", b.name, {"aberto_em": now_datetime(), "aberturas": 1})
        c.db_set("ab_decidir_em", _passado())
        for _ in range(10):
            envio.processar()
        c.reload()
        self.assertEqual((c.ab_estado, c.ab_vencedor), ("Vencedor escolhido", "B"))
        self.assertIn("Vencedor: B", c.ab_resultado)
        self.assertFalse(frappe.db.count("Envio de Marketing", {"campanha": c.name, "estado": ("in", ["Em espera", "Na fila"])}))
        self.assertEqual(c.estado, "Enviada")
        from orbit.marketing import estatisticas
        r = estatisticas.resultados(c.name)["ab"]
        self.assertEqual((r["vencedor"], r["contas"]["B"]["abriram"]), ("B", 1))

    def test_ab_lista_pequena_e_regras(self):
        from orbit.marketing import ab
        c = self._campanha(ab_activo=1, ab_assunto_b="Outro")
        minimo = ab.MINIMO_LISTA
        ab.MINIMO_LISTA = 10 ** 6
        try:
            self._sair(c)
        finally:
            ab.MINIMO_LISTA = minimo
        c.reload()
        self.assertEqual(c.ab_estado, "Sem teste (lista pequena)")
        self.assertFalse(frappe.db.count("Envio de Marketing", {"campanha": c.name, "estado": "Em espera"}))
        papeis = ab.repartir(1000, 20, semente=1)
        self.assertEqual((papeis.count("A"), papeis.count("B"), papeis.count("")), (100, 100, 800))
        self.assertEqual(ab.vencedor({"A": {"abertura": 10, "clicaram": 0}, "B": {"abertura": 12, "clicaram": 0}}, "Cliques")[0], "B")
        self.assertEqual(ab.vencedor({"A": {"clique": 1, "clicaram": 1, "abertura": 5}, "B": {"clique": 1, "clicaram": 1, "abertura": 9}}, "Cliques")[0], "A")
        self.assertEqual(ab.vencedor({}, "Aberturas")[0], "A")

    def test_hora_habitual(self):
        from frappe.utils import get_datetime
        from orbit.marketing import ab
        for h in (10, 10, 15):
            frappe.get_doc({"doctype": "Evento de Marketing", "email": "hora@exemplo.invalid", "tipo": "Abertura",
                            "quando": f"2026-11-0{h % 9 + 1} {h}:20:00"}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Evento de Marketing", "email": "hora@exemplo.invalid", "tipo": "Abertura",
                        "quando": "2026-11-05 03:00:00", "automatico": 1}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Evento de Marketing", "email": "pouco@exemplo.invalid", "tipo": "Abertura",
                        "quando": "2026-11-05 09:00:00"}).insert(ignore_permissions=True)
        self.assertEqual(ab.horas_habituais(["HORA@exemplo.invalid", "pouco@exemplo.invalid"]), {"hora@exemplo.invalid": 10})
        self.assertEqual(ab.hora_de_saida(10, "2026-12-04 08:00:00"), get_datetime("2026-12-04 10:00:00"))
        self.assertIsNone(ab.hora_de_saida(10, "2026-12-04 11:00:00"))

    def test_campos_de_consentimento(self):
        meta = frappe.get_meta("Contact")
        for campo in consentimento.NOMES:
            self.assertTrue(meta.has_field(campo), campo)
        self.assertTrue(meta.track_changes)

    def test_entrada_no_ecra_de_apps(self):
        from orbit import apps, marca
        marca.repor_atalhos()
        icone = frappe.db.get_value("Desktop Icon", {"label": "Marketing"},
                                    ["link", "logo_url", "hidden"], as_dict=True)
        self.assertEqual(icone.link, "/app/campanha-de-marketing")
        self.assertEqual(icone.logo_url, "/assets/orbit/icons/apps/marketing.svg")
        self.assertFalse(icone.hidden)
        self.assertIn("marketing", apps.activas())

    def test_ponte_do_portal(self):
        from orbit.marketing import mensagem, ponte
        r = ponte.definicoes({"marca_nome": "Exemplo", "cor_primaria": "#0b3d91", "plano_contactos": 1000,
                              "redes": {"facebook": "https://facebook.com/x"}, "chave_desconhecida": "x"})
        self.assertTrue(r["ok"])
        frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")
        d = mensagem.definicoes()
        self.assertEqual((d.marca_nome, d.cor_primaria, d.plano_contactos), ("Exemplo", "#0b3d91", 1000))
        self.assertFalse(d.get("chave_desconhecida"))
        ponte.definicoes({"plano_contactos": 0})

        o = ponte.opcoes({})
        self.assertIn("Todos", [s["nome"] for s in o["segmentos"]])
        self.assertIn("Novidades", o["assuntos"])

        pedido = {"portal_ref": "portal-teste-1", "titulo": "Do portal", "modelo": "Promoção",
                  "linha_assunto": "Só esta semana", "texto": "Texto da IA.", "segmentos": ["Todos", "Não existe"],
                  "assunto": "Novidades", "estado": "Enviada", "aprovada_por": "admin@stratechna.com",
                  "itens": [{"titulo": "A", "texto": "b"}], "produtos": [{"nome": "P", "preco": "1 €"}]}
        r = ponte.campanha(pedido)
        self.assertTrue(r["ok"], r)
        c = frappe.get_doc("Campanha de Marketing", r["nome"])
        self.assertEqual((c.estado, c.origem), ("Para aprovação", "Portal"))
        self.assertEqual([s.segmento for s in c.segmentos], ["Todos"])
        self.assertTrue(ponte.campanha(pedido)["repetido"])
        com_blocos = ponte.campanha({**pedido, "portal_ref": "portal-teste-blocos",
                                     "blocos": [{"tipo": "Título", "titulo": "Do editor", "alinhar": "Centro"},
                                                {"tipo": "Inventado", "titulo": "fora"}, {"tipo": "Separador"}]})
        cb = frappe.get_doc("Campanha de Marketing", com_blocos["nome"])
        self.assertEqual([b.tipo for b in cb.blocos], ["Título", "Separador"])
        self.assertIn("Do editor", mensagem.compor(cb, {"nome": "X"})["html"])
        self.assertFalse(ponte.campanha({**pedido, "portal_ref": "portal-teste-2", "segmentos": ["Não existe"]})["ok"])
        self.assertFalse(ponte.campanha({**pedido, "portal_ref": "portal-teste-3", "modelo": "Inventado"})["ok"])
        self.assertIn("portal-teste-1", [x.portal_ref for x in ponte.resultados({})["campanhas"]])

    def test_campanha_nova_nasce_sempre_em_rascunho(self):
        c = self._campanha(estado="Enviada", origem="Portal")
        self.assertEqual((c.estado, c.origem), ("Rascunho", "Orbit"))

    def test_devolucao_e_queixa_suprimem(self):
        from orbit.marketing import ponte
        _contacto("devolve@exemplo.invalid", nome="Dev")
        _contacto("queixa@exemplo.invalid", nome="Que")
        self.assertTrue(ponte.evento({"tipo": "devolvido", "emails": ["devolve@exemplo.invalid"],
                                      "detalhe": "550 5.1.1 user unknown"})["ok"])
        self.assertTrue(ponte.evento({"tipo": "queixa", "emails": ["queixa@exemplo.invalid"]})["ok"])
        self.assertFalse(ponte.evento({"tipo": "outro"})["ok"])
        emails = {r["email"] for r in destinatarios.contactaveis()}
        self.assertNotIn("devolve@exemplo.invalid", emails)
        self.assertNotIn("queixa@exemplo.invalid", emails)
        nome = frappe.db.get_value("Contact Email", {"email_id": "queixa@exemplo.invalid"}, "parent")
        self.assertEqual(frappe.db.get_value("Contact", nome, "mkt_estado"), "Retirou")
        nome = frappe.db.get_value("Contact Email", {"email_id": "devolve@exemplo.invalid"}, "parent")
        self.assertEqual(frappe.db.get_value("Contact", nome, "mkt_estado"), "Pode receber")

    def test_travao_para_a_campanha(self):
        c = self._campanha()
        c.submeter()
        c.aprovar()
        c.agendar(_passado())
        envio.processar()
        c.reload()
        for n in range(envio.AMOSTRA):
            frappe.get_doc({"doctype": "Envio de Marketing", "campanha": c.name, "email": f"t{n}@exemplo.invalid",
                            "estado": "Devolvido" if n < 10 else "Enviado", "token": f"{n:032d}"}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Envio de Marketing", "campanha": c.name, "email": "fila@exemplo.invalid",
                        "estado": "Na fila", "token": "f" * 32}).insert(ignore_permissions=True)
        c.db_set("estado", "A enviar")
        self.assertIn("devoluções", envio.travao(c.name))
        envio.despachar(c)
        c.reload()
        self.assertEqual(c.estado, "Pausada")
        self.assertEqual(frappe.db.get_value("Envio de Marketing", {"token": "f" * 32}, "estado"), "Na fila")

    def test_automacoes_com_loja_simulada(self):
        from unittest.mock import patch
        from frappe.utils import add_days, nowdate
        from orbit.marketing import automacoes, loja
        _contacto("cliente@exemplo.invalid", base="cliente", nome="Cli")
        encomenda = {"name": "SO-1", "email": "cliente@exemplo.invalid", "data": add_days(nowdate(), -20),
                     "creation": add_days(nowdate(), -20),
                     "itens": [{"item_code": "FORNO", "item_name": "Forno", "item_group": "Fornos", "qty": 1}]}
        produtos = [{"item_code": "LUVAS", "nome": "Luvas", "url": "https://loja.invalid/?post_type=product&p=7",
                     "preco": "9,90 €", "imagem": None}]
        a = frappe.get_doc({"doctype": "Automacao de Marketing", "tipo": "Venda cruzada", "dias_apos": 14,
                            "linha_assunto": "Para acompanhar", "texto": "{{nome}}, veja isto."}).insert()
        a.submeter()
        a.aprovar()
        a.db_set("activa_desde", add_days(nowdate(), -30))
        a.reload()
        with patch.object(loja, "encomendas", return_value=[encomenda]), \
                patch.object(loja, "mais_vendidos", return_value=produtos):
            r = automacoes.correr_uma(a)
            self.assertEqual(r["entraram"], 1, r)
            self.assertEqual(automacoes.correr_uma(a)["entraram"], 0)        # uma vez por motivo
        e = frappe.get_all("Envio de Marketing", filters={"automacao": a.name}, fields=["ref", "estado", "dados", "token"])[0]
        self.assertEqual((e.ref, e.estado), ("venda_cruzada:SO-1", "Na fila"))
        envio.processar()                                                   # simulação
        self.assertEqual(frappe.db.get_value("Envio de Marketing", {"token": e.token}, "estado"), "Simulado")
        # a ligação do produto DELE: a posição vem da própria mensagem, que
        # põe o botão primeiro quando o há (esta automação não tem)
        import json as _json
        from orbit.marketing import mensagem
        lig = modelos.ligacoes(mensagem.conteudo(a, _json.loads(e.dados)))
        publico.ir(e.token, lig.index(produtos[0]["url"]))
        self.assertEqual(frappe.local.response.get("location"), produtos[0]["url"])
        # o tecto de frequência: outra automação não lhe escreve na mesma semana
        b = frappe.get_doc({"doctype": "Automacao de Marketing", "tipo": "Depois da compra", "dias_apos": 7,
                            "linha_assunto": "Obrigado", "texto": "Obrigado."}).insert()
        b.submeter()
        b.aprovar()
        b.db_set("activa_desde", add_days(nowdate(), -30))
        b.reload()
        with patch.object(loja, "encomendas", return_value=[encomenda]):
            self.assertEqual(automacoes.correr_uma(b)["entraram"], 0)
        a.pausar()
        a.reload()
        self.assertEqual(a.estado, "Pausada")

    def test_marca_por_onde_o_contacto_entrou(self):
        """16-12-2026: JFusados à nascença, Arnox minutos depois por emails antigos → as boas-vindas são da JFusados."""
        from orbit.marketing.destinatarios import _marca_origem
        c = frappe._dict(creation="2026-12-16 10:10:14")
        a_nascenca = frappe._dict(marca="JFusados", creation="2026-12-16 10:10:14")
        depois = frappe._dict(marca="Arnox", creation="2026-12-16 10:11:53")
        self.assertEqual(_marca_origem(c, a_nascenca, "Arnox"), "JFusados")
        self.assertEqual(_marca_origem(c, depois, "JFusados"), "JFusados")
        self.assertEqual(_marca_origem(c, depois, None), "Arnox")
        self.assertIsNone(_marca_origem(c, None, None))

    def test_automacao_fora_do_plano(self):
        from orbit.marketing import ponte
        ponte.definicoes({"plano_automacoes": "boas_vindas"})
        frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")
        try:
            with self.assertRaises(frappe.ValidationError):
                frappe.get_doc({"doctype": "Automacao de Marketing", "tipo": "Reactivação",
                                "linha_assunto": "x", "texto": "y"}).insert()
        finally:
            ponte.definicoes({"plano_automacoes": ""})
            frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")

    def test_menu_e_galeria(self):
        from orbit.marketing import menu
        from orbit.marketing.page.modelos_de_email.modelos_de_email import galeria
        menu.garantir()                       # nunca falha, mesmo com a barra arquivada (Frappe 16.62)
        itens = [i.link_to for i in frappe.get_doc("Workspace Sidebar", "Marketing").items] \
            if frappe.db.exists("Workspace Sidebar", "Marketing") else []
        for alvo in ("Campanha de Marketing", "Automacao de Marketing", "Segmento de Marketing",
                     "Supressao de Marketing", "Definicoes de Marketing", "modelos-de-email"):
            if itens:
                self.assertIn(alvo, itens)
        g = galeria()
        self.assertEqual(len(g), len(modelos.MODELOS))
        self.assertTrue(all("<mj-" not in m["html"] for m in g))

    def test_aprovada_no_portal_entra_aprovada(self):
        from orbit.marketing import ponte
        r = ponte.campanha({"portal_ref": "portal-aprovada-1", "titulo": "Do portal", "modelo": "Novidades",
                            "linha_assunto": "x", "texto": "y", "segmentos": ["Todos"],
                            "aprovada_pelo_cliente": "cliente@exemplo.invalid", "aprovada_pelo_cliente_em": "2026-10-03"})
        self.assertEqual(frappe.db.get_value("Campanha de Marketing", r["nome"], "estado"), "Aprovada")

    def test_volume_do_plano(self):
        from orbit.marketing import ponte, volume
        ponte.definicoes({"plano_envios_mes": 1})
        frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")
        try:
            frappe.get_doc({"doctype": "Envio de Marketing", "email": "vol@exemplo.invalid", "estado": "Enviado",
                            "token": "v" * 32}).insert(ignore_permissions=True)
            self.assertFalse(volume.cabe(1))
            c = self._campanha()
            with self.assertRaises(frappe.ValidationError):
                c.submeter()
            r = ponte.resumo_mes({})
            self.assertTrue(r["ok"])
            self.assertEqual(r["volume"]["limite"], 1)
        finally:
            ponte.definicoes({"plano_envios_mes": 0})
            frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")

    def test_so_quem_pode_receber(self):
        emails = {r["email"] for r in destinatarios.contactaveis()}
        self.assertIn("pode@exemplo.invalid", emails)
        self.assertNotIn("semregisto@exemplo.invalid", emails)
        self.assertNotIn("retirou@exemplo.invalid", emails)

    def test_segmento_por_assunto(self):
        self.assertEqual({r["email"] for r in destinatarios.do_segmento("Promoções")}, {"pode@exemplo.invalid"})

    def test_previsualizar_rascunho_sem_gravar(self):
        from orbit.marketing.mensagem import previsualizar_rascunho
        r = previsualizar_rascunho({"modelo": "Promoção", "titulo_email": "Olá {{nome}}", "linha_assunto": "Saldos",
                                    "destaque_texto": "-30%", "produtos": [{"nome": "Cadeira", "preco": "49 €"}]})
        self.assertEqual(r["assunto"], "Saldos")
        self.assertIn("Olá Maria", r["html"])
        self.assertIn("-30%", r["html"])
        self.assertIn("Cadeira", r["html"])

    def test_blocos_pela_ordem_e_medidos(self):
        k = {"modelo": "relacao", "produtos": [{"nome": "Cadeira", "url": "https://exemplo.invalid/p"}],
             "blocos": [{"tipo": "Faixa de destaque", "titulo": "-40%"},
                        {"tipo": "Texto", "texto": "Primeiro\n\nSegundo"},
                        {"tipo": "Produtos", "colunas": "2"},
                        {"tipo": "Botão", "botao_texto": "Comprar", "url": "https://exemplo.invalid/b"},
                        {"tipo": "Separador"}, {"tipo": "Espaço"}]}
        html = modelos.gerar(k, {}, ir=lambda u: f"MEDIDO[{u}]", remover="#", motivo="m", legal_texto="L")
        self.assertNotIn("<mj-", html)
        self.assertLess(html.index("-40%"), html.index("Primeiro"))
        self.assertLess(html.index("Segundo"), html.index("Cadeira"))
        self.assertIn("MEDIDO[https://exemplo.invalid/b]", html)
        self.assertIn("https://exemplo.invalid/b", modelos.ligacoes(k))

    def test_montar_blocos_a_partir_do_modelo(self):
        for chave in modelos.MODELOS:
            ex = modelos.exemplo(chave)
            blocos = modelos.blocos_do_modelo(chave, ex)
            self.assertTrue(blocos, chave)
            html = modelos.gerar({**ex, "blocos": blocos}, {}, ir=lambda u: u or "#", remover="#",
                                 motivo="m", legal_texto="L")
            self.assertNotIn("<mj-", html, chave)
        c = self._campanha(modelo="Promoção", titulo_email="Saldos", destaque_texto="-30%")
        c.montar_blocos()
        c.reload()
        self.assertEqual([b.tipo for b in c.blocos][:2], ["Faixa de destaque", "Título"])
        self.assertEqual(c.blocos[0].titulo, "-30%")
        c.blocos[1].titulo = "Olá {{nome}}"
        c.save()
        html = mensagem.compor(c, {"nome": "Rita"})["html"]
        self.assertIn("Olá Rita", html)
        c.submeter()
        c.blocos[1].titulo = "Mudado por baixo"
        with self.assertRaises(frappe.ValidationError):
            c.save()

    def test_blocos_novos_e_imagens_a_medida(self):
        pedidos = []

        def img(u, w, h):
            pedidos.append((u, w, h))
            return f"{u}#{w}x{h}"
        k = {"modelo": "relacao", "itens": [{"titulo": "98%", "texto": "renovam"}],
             "produtos": [{"nome": "Cadeira", "preco": "49 €", "preco_antigo": "69 €", "etiqueta": "Novo",
                           "imagem": "https://exemplo.invalid/c.jpg", "url": "https://exemplo.invalid/p"}],
             "blocos": [{"tipo": "Imagem e texto", "rotulo": "Equipa", "titulo": "Lado a lado", "texto": "Texto",
                         "imagem": "https://exemplo.invalid/a.jpg", "posicao": "Imagem à direita"},
                        {"tipo": "Números"}, {"tipo": "Testemunho", "texto": "Muito bom", "titulo": "Ana"},
                        {"tipo": "Galeria", "imagem": "https://exemplo.invalid/g1.jpg", "imagem_2": "https://exemplo.invalid/g2.jpg"},
                        {"tipo": "Cupão", "titulo": "BEMVINDO10"},
                        {"tipo": "Faixa de chamada", "titulo": "Vamos?", "botao_texto": "Sim", "url": "https://exemplo.invalid/s"},
                        {"tipo": "Produtos"}]}
        html = modelos.gerar(k, {}, ir=lambda u: u or "#", remover="#", motivo="m", legal_texto="L", img=img)
        self.assertNotIn("<mj-", html)
        for texto in ("Lado a lado", "98%", "Muito bom", "BEMVINDO10", "Vamos?", "69 €", "Novo"):
            self.assertIn(texto, html)
        self.assertIn('direction="rtl"', modelos._imagem_texto(modelos._Tema({}), k["blocos"][0], lambda u: u))
        # Toda a imagem é pedida com medidas: nenhuma sai sem recorte.
        self.assertTrue(pedidos and all(w for _, w, _ in pedidos))
        self.assertIn("https://exemplo.invalid/c.jpg#", html)

    def test_cabecalho_escuro_com_logotipo_para_fundo_escuro(self):
        ident = {"nome": "Marca", "cores": {"primaria": "#22303d", "acento": "#cc0000"},
                 "logotipos": {"claro": "https://exemplo.invalid/claro.png", "escuro": "https://exemplo.invalid/escuro.png"}}
        html = modelos.gerar(modelos.exemplo("novidades"), ident, ir=lambda u: u or "#", remover="#",
                             motivo="m", legal_texto="L")
        self.assertIn("escuro.png", html)
        self.assertIn("#cc0000", html.lower())

    def test_modelos_com_texto_de_partida(self):
        # 04-12-2026: datas do ano e estruturas novas — texto de partida com [ ] para completar, blocos já montados
        opcoes = frappe.get_meta("Campanha de Marketing").get_field("modelo").options.split("\n")
        for chave in modelos.INICIOS:
            self.assertIn(modelos.MODELOS[chave]["nome"], opcoes, chave)
            i = modelos.inicio(chave)
            self.assertTrue(i["blocos"] and i["linha_assunto"], chave)
            self.assertEqual(modelos.POR_NOME[i["modelo"]], chave)
            ex = modelos.exemplo(chave)
            html = modelos.gerar({**ex, "blocos": modelos.blocos_do_modelo(chave, ex)}, {}, ir=lambda u: u or "#",
                                 remover="#", motivo="m", legal_texto="L")
            self.assertNotIn("<mj-", html, chave)
            self.assertNotRegex(re.sub(r"<!--.*?-->", "", html, flags=re.S), r"\[[^\[\]<>{}]{1,60}\]", chave)
        self.assertIsNone(modelos.inicio("newsletter"))
        c = self._campanha(**{k: v for k, v in modelos.inicio("natal").items() if k not in ("blocos", "itens")})
        for b in modelos.inicio("natal")["blocos"]:
            c.append("blocos", b)
        from orbit.marketing import verificar
        r = verificar.avaliar(c, ligacoes=False)
        self.assertTrue(any("Falta completar" in x["texto"] and "[data]" in x["texto"] for x in r), r)

    def test_doze_modelos(self):
        for chave in modelos.MODELOS:
            html = modelos.gerar(modelos.exemplo(chave), {}, ir=lambda u: u or "#", remover="#",
                                 motivo="m", legal_texto="L")
            self.assertNotIn("<mj-", html, chave)

    def test_ciclo_em_simulacao(self):
        c = self._campanha(assunto_marketing="Novidades")
        self.assertEqual(c.estado, "Rascunho")
        c.submeter()
        self.assertEqual(c.estado, "Para aprovação")
        with self.assertRaises(frappe.ValidationError):
            c.rejeitar("")
        c.aprovar()
        self.assertEqual(c.estado, "Aprovada")
        c.agendar(_passado())
        for _ in range(6):                               # 4 por minuto com o limite por omissão
            envio.processar()
        c.reload()
        self.assertEqual(c.estado, "Enviada")
        self.assertTrue(c.simulada)
        estados = frappe.get_all("Envio de Marketing", filters={"campanha": c.name}, pluck="estado")
        self.assertTrue(estados and set(estados) == {"Simulado"}, estados)

    def test_fora_de_rascunho_nao_se_altera(self):
        c = self._campanha()
        c.submeter()
        c.reload()
        c.linha_assunto = "Outra coisa"
        with self.assertRaises(frappe.ValidationError):
            c.save()

    def test_envio_real_leva_remocao_num_clique(self):
        if not frappe.db.exists("Email Account", "Marketing Teste"):
            frappe.get_doc({"doctype": "Email Account", "email_account_name": "Marketing Teste",
                            "email_id": "novidades@exemplo.invalid", "enable_outgoing": 1,
                            "smtp_server": "localhost", "smtp_port": "25", "no_smtp_authentication": 1,
                            "awaiting_password": 0}).insert(ignore_permissions=True)
        d = frappe.get_single("Definicoes de Marketing")
        d.update({"email_account": "Marketing Teste", "legal_texto": "Exemplo, Lda\nRua X\nNIF 500000000",
                  "modo": "Real", "limite_hora": 600})
        d.save()
        frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")
        try:
            c = self._campanha()
            self._sair(c)
            envios = frappe.get_all("Envio de Marketing", filters={"campanha": c.name},
                                    fields=["estado", "email_queue", "erro"])
            self.assertTrue(envios and all(x.estado == "Enviado" and x.email_queue for x in envios), envios)
            m = frappe.db.get_value("Email Queue", envios[0].email_queue, "message")
            self.assertIn("List-Unsubscribe: <", m)
            self.assertIn("List-Unsubscribe-Post: List-Unsubscribe=One-Click", m)
            self.assertIn("orbit.marketing.publico.aberto", m)
            self.assertNotIn("X-List-Unsubscribe", m)
            self.assertIn("X-Orbit-Envio:", m)
            self.assertIn("X-Orbit-Tenant:", m)
        finally:
            d.reload()
            d.modo = "Simular"
            d.save()
            frappe.clear_document_cache("Definicoes de Marketing", "Definicoes de Marketing")

    def test_remover_escreve_no_crm(self):
        c = self._campanha(assunto_marketing="Novidades")
        self._sair(c)
        t = frappe.get_all("Envio de Marketing", filters={"campanha": c.name, "email": "pode2@exemplo.invalid"},
                           pluck="token")[0]
        self.assertEqual(publico.remover(t, tudo=False)["saiu_de"], "Novidades")
        self.assertNotIn("pode2@exemplo.invalid", {r["email"] for r in destinatarios.contactaveis("Novidades")})
        self.assertIn("pode2@exemplo.invalid", {r["email"] for r in destinatarios.contactaveis()})
        publico.remover(t, tudo=True)
        nome = frappe.db.get_value("Contact Email", {"email_id": "pode2@exemplo.invalid"}, "parent")
        self.assertEqual(frappe.db.get_value("Contact", nome, "mkt_estado"), "Retirou")
        self.assertNotIn("pode2@exemplo.invalid", {r["email"] for r in destinatarios.contactaveis()})

    def test_clique_so_por_indice(self):
        c = self._campanha()
        self._sair(c)
        t = frappe.get_all("Envio de Marketing", filters={"campanha": c.name}, pluck="token")[0]
        publico.ir(t, 0)
        self.assertEqual(frappe.local.response.get("location"), "https://exemplo.invalid/a")
        with self.assertRaises(frappe.DoesNotExistError):
            publico.ir(t, 7)


class TestEventos(IntegrationTestCase):
    """E1 das estatísticas: cada acontecimento num «Evento de Marketing»; os automáticos fora dos contadores."""

    def test_classificacao_pelo_agente(self):
        from orbit.marketing import eventos
        iphone = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Mobile/15E148")
        gmail = "Mozilla/5.0 (Windows NT 5.1; rv:11.0) Gecko Firefox/11.0 (via ggpht.com GoogleImageProxy)"
        self.assertEqual(eventos.dispositivo(iphone), "Telemóvel")
        self.assertEqual(eventos.programa(iphone), "Apple Mail")
        self.assertEqual(eventos.programa(gmail), "Gmail")
        self.assertEqual(eventos.dispositivo("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)"), "Tablet")
        self.assertFalse(eventos.automatico(iphone, "85.1.2.3"))
        self.assertFalse(eventos.automatico(gmail))
        self.assertTrue(eventos.automatico("Mozilla/5.0"))                  # Apple MPP
        self.assertTrue(eventos.automatico(iphone, "17.58.1.2"))            # rede da Apple
        self.assertTrue(eventos.automatico("Mozilla/5.0 (compatible; Barracuda Sentinel)"))
        self.assertTrue(eventos.automatico(""))

    def test_utm_so_nos_dominios_do_cliente(self):
        from unittest.mock import patch
        from orbit.marketing import eventos
        with patch.object(eventos, "_dominios_do_cliente", return_value={"exemplo.pt"}):
            u = eventos.com_utm("https://www.exemplo.pt/loja?x=1", "MKT-1", 0)
            self.assertIn("utm_source=orbit", u)
            self.assertIn("utm_campaign=MKT-1", u)
            self.assertIn("utm_content=ligacao-1", u)
            self.assertIn("x=1", u)
            self.assertIn("utm_source=outro", eventos.com_utm("https://exemplo.pt/?utm_source=outro", "MKT-1", 0))
            self.assertNotIn("utm_source=orbit", eventos.com_utm("https://exemplo.pt/?utm_source=outro", "MKT-1", 0))
            self.assertEqual(eventos.com_utm("https://terceiro.com/a", "MKT-1", 0), "https://terceiro.com/a")
            self.assertEqual(eventos.com_utm("mailto:a@exemplo.pt", "MKT-1", 0), "mailto:a@exemplo.pt")

    def _envio(self):
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Eventos", "modelo": "Novidades",
                            "linha_assunto": "Eventos", "texto": "Olá", "cta_texto": "Ver",
                            "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True)
        t = frappe.generate_hash(length=32)
        e = frappe.get_doc({"doctype": "Envio de Marketing", "campanha": c.name, "email": "ev@exemplo.invalid",
                            "estado": "Enviado", "token": t})
        e.flags.ignore_mandatory = True
        e.insert(ignore_permissions=True)
        return e

    def test_abertura_e_clique(self):
        from unittest.mock import patch
        from orbit.marketing import eventos
        e = self._envio()
        pessoa = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko)"
        with patch.object(eventos, "_agente", return_value="Mozilla/5.0"), patch.object(eventos, "_ip", return_value=""):
            publico.aberto(e.token)                                         # Apple MPP
        self.assertEqual(frappe.db.get_value("Envio de Marketing", e.name, "aberturas") or 0, 0)
        with patch.object(eventos, "_agente", return_value=pessoa), patch.object(eventos, "_ip", return_value="85.1.2.3"):
            publico.aberto(e.token)
            publico.remover(e.token, tudo=False)
        self.assertEqual(frappe.db.get_value("Envio de Marketing", e.name, "aberturas"), 1)
        ev = frappe.get_all("Evento de Marketing", filters={"envio": e.name}, fields=["tipo", "automatico", "dispositivo"],
                            order_by="creation")
        self.assertEqual([(x.tipo, x.automatico) for x in ev][:2], [("Abertura", 1), ("Abertura", 0)])
        self.assertEqual(ev[1].dispositivo, "Computador")
        self.assertIn("Saída", [x.tipo for x in ev])

    def test_entregas_do_ses_em_lote(self):
        from orbit.marketing import ponte
        e = self._envio()
        r = ponte.evento({"tipo": "lote", "eventos": [
            {"tipo": "atraso", "token": e.token, "quando": "2026-12-03T10:00:00.000Z"},
            {"tipo": "entrega", "token": e.token, "quando": "2026-12-03T10:05:00.000Z"},
            {"tipo": "entrega", "token": e.token, "quando": "2026-12-03T10:05:00.000Z"},   # o SNS repete
            {"tipo": "entrega", "token": "x" * 32}]})
        self.assertEqual(r["resultado"], {"ok": 2, "repetido": 1, "sem envio": 1})
        self.assertTrue(frappe.db.get_value("Envio de Marketing", e.name, "entregue_em"))
        tipos = frappe.get_all("Evento de Marketing", filters={"envio": e.name}, pluck="tipo")
        self.assertEqual(sorted(tipos), ["Atraso", "Entrega"])


class TestResultados(IntegrationTestCase):
    """E3: resultados da campanha, mapa de cliques e reenvio a quem não abriu."""

    def test_resultados_e_reenvio(self):
        from orbit.marketing import estatisticas, eventos
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Resultados", "modelo": "Novidades",
                            "linha_assunto": "Novidades de dezembro", "texto": "Olá", "cta_texto": "Ver",
                            "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True)
        envios = []
        for i, email in enumerate(("r1@exemplo.invalid", "r2@exemplo.invalid", "r3@exemplo.invalid")):
            e = frappe.get_doc({"doctype": "Envio de Marketing", "campanha": c.name, "email": email, "estado": "Enviado",
                                "token": frappe.generate_hash(length=32), "enviado_em": now_datetime(),
                                "entregue_em": now_datetime()})
            e.insert(ignore_permissions=True)
            envios.append(e)
        frappe.db.set_value("Envio de Marketing", envios[0].name, {"aberto_em": now_datetime(), "aberturas": 1,
                                                                   "clicado_em": now_datetime(), "cliques": 1})
        eventos.registar(envios[0], "Abertura", automatico_=False, detalhe_ua=False)
        eventos.registar(envios[0], "Clique", ligacao_indice=0, ligacao="https://exemplo.invalid/a",
                         automatico_=False, detalhe_ua=False)
        eventos.registar(envios[1], "Abertura", automatico_=True, detalhe_ua=False)     # Apple MPP
        r = estatisticas.resultados(c.name)
        s = r["resumo"]
        self.assertEqual((s["entregues"], s["abriram"], s["clicaram"], s["automaticas"]), (3, 1, 1, 1))
        self.assertEqual(s["taxas"]["abertura"], 33.3)
        self.assertFalse(s["base_estimada"])
        self.assertEqual(r["ligacoes"][0]["pessoas"], 1)
        self.assertEqual(sum(h["cliques"] for h in r["horas"]), 1)
        self.assertIn("100 % · 1", r["mapa"] or "")
        self.assertEqual(estatisticas.pessoas(c.name, "nao_abriu")["total"], 2)
        pn = estatisticas.painel(30)                                        # E4
        self.assertGreaterEqual(pn["actual"]["enviados"], 3)
        self.assertIn(c.name, [x["name"] for x in pn["campanhas"]])
        self.assertTrue(pn["meses"])
        self.assertEqual(estatisticas.painel(30, marca="Marca que não existe")["actual"]["enviados"], 0)
        c.db_set("estado", "Enviada")
        from orbit.marketing import ponte                                   # E7: o que o portal lê
        lida = {x["name"]: x for x in ponte.resultados({})["campanhas"]}[c.name]
        self.assertEqual(lida["estatisticas"]["taxas"]["abertura"], 33.3)
        self.assertEqual(lida["estatisticas"]["ligacoes"][0]["pessoas"], 1)
        mes = {x["name"]: x for x in ponte.resumo_mes({})["campanhas"]}[c.name]
        self.assertEqual((mes["entregues"], mes["aberturas"], mes["devolvidos"]), (3, 1, 0))
        x = estatisticas.reenviar_a_quem_nao_abriu(c.name)
        nova = frappe.get_doc("Campanha de Marketing", x["name"])
        self.assertEqual((nova.estado, x["destinatarios"]), ("Rascunho", 2))
        self.assertTrue(nova.linha_assunto.startswith("Ainda vai a tempo"))
        from orbit.marketing import destinatarios
        base = [{"email": "r1@exemplo.invalid"}, {"email": "r2@exemplo.invalid"}, {"email": "r3@exemplo.invalid"}]
        self.assertEqual({b["email"] for b in destinatarios.do_segmento(x["segmento"], base)},
                         {"r2@exemplo.invalid", "r3@exemplo.invalid"})


class TestEnvolvimento(IntegrationTestCase):
    """E5 (03-12-2026): envolvimento, regras de segmento e emails de marketing na cronologia do CRM."""

    def _envio(self, c, email, quando, aberto=None, clicado=None):
        e = frappe.get_doc({"doctype": "Envio de Marketing", "campanha": c, "email": email, "estado": "Enviado",
                            "token": frappe.generate_hash(length=32), "enviado_em": quando,
                            "aberto_em": aberto, "aberturas": 1 if aberto else 0,
                            "clicado_em": clicado, "cliques": 1 if clicado else 0})
        e.insert(ignore_permissions=True)
        return e

    def test_niveis_e_regras(self):
        from frappe.utils import add_days
        from orbit.marketing import destinatarios, envolvimento
        agora = now_datetime()
        antigo = add_days(agora, -200)
        cs = []
        for i in range(3):
            cs.append(frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": f"Env {i}", "modelo": "Novidades",
                                      "linha_assunto": f"Env {i}", "texto": "Olá", "cta_texto": "Ver",
                                      "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True).name)
        self._envio(cs[0], "activo@exemplo.invalid", agora, clicado=agora, aberto=agora)
        self._envio(cs[0], "morno@exemplo.invalid", agora, aberto=agora)
        self._envio(cs[0], "frio@exemplo.invalid", antigo, aberto=antigo)
        for i, c in enumerate(cs):
            self._envio(c, "nunca@exemplo.invalid", add_days(agora, -i))
            self._envio(c, "frio@exemplo.invalid", add_days(agora, -i))
        n = envolvimento.calcular(["activo@exemplo.invalid", "morno@exemplo.invalid", "frio@exemplo.invalid",
                                   "nunca@exemplo.invalid", "ninguem@exemplo.invalid"])
        self.assertEqual(n, {"activo@exemplo.invalid": "Activo", "morno@exemplo.invalid": "Morno",
                             "frio@exemplo.invalid": "Frio", "nunca@exemplo.invalid": "Nunca abriu"})
        base = [{"email": e} for e in ("activo@exemplo.invalid", "morno@exemplo.invalid", "frio@exemplo.invalid",
                                       "nunca@exemplo.invalid")]
        frio = destinatarios.filtrar(base, [{"regra": "Envolvimento é", "valor": "Frio", "negar": 0}])
        self.assertEqual([b["email"] for b in frio], ["frio@exemplo.invalid"])
        tres = destinatarios.filtrar(base, [{"regra": "Não abriu nas últimas N campanhas", "valor": "3", "negar": 0}])
        self.assertEqual({b["email"] for b in tres}, {"nunca@exemplo.invalid", "frio@exemplo.invalid"})
        hist = envolvimento.da_pessoa(["ACTIVO@exemplo.invalid"])
        self.assertEqual(len(hist), 1)
        self.assertIn("Abriu", hist[0]["texto"])
        self.assertEqual(hist[0]["titulo"], "Env 0")
        from orbit.marketing import segmentos
        self.assertIn("Envolvimento é", segmentos.TIPOS)
        self.assertIn("Clicou na campanha", segmentos.TIPOS)   # já não se perde ao gravar pelo ecrã

    def test_campo_actualizado_de_noite(self):
        from orbit.marketing import envolvimento
        if not frappe.db.has_column("Contact", "mkt_envolvimento"):
            self.skipTest("sem o campo")
        ct = frappe.get_doc({"doctype": "Contact", "first_name": "Envolvido",
                             "email_ids": [{"email_id": "envolvido@exemplo.invalid", "is_primary": 1}]}
                            ).insert(ignore_permissions=True)
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Noite", "modelo": "Novidades",
                            "linha_assunto": "Noite", "texto": "Olá", "cta_texto": "Ver",
                            "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True)
        self._envio(c.name, "envolvido@exemplo.invalid", now_datetime(), aberto=now_datetime())
        envolvimento.actualizar(commit=False)
        self.assertEqual(frappe.db.get_value("Contact", ct.name, "mkt_envolvimento"), "Morno")


class TestReceita(IntegrationTestCase):
    """E6 (04-12-2026): encomendas das lojas atribuídas às campanhas (UTM ganha; senão, clique nos 7 dias)."""

    def _encomenda(self, ref, **v):
        d = frappe.get_doc({"doctype": "Encomenda da Loja", "referencia": ref, "canal": "loja-ensaio.invalid",
                            "numero": ref.split("#")[-1], "origem": "Espelho", **v})
        d.flags.ignore_links = True
        d.insert(ignore_permissions=True)
        return d

    def test_atribuicao_e_receita(self):
        from frappe.utils import add_days
        from orbit.marketing import receita
        if not frappe.db.has_column("Encomenda da Loja", "mkt_campanha"):
            self.skipTest("sem os campos")
        agora = now_datetime()
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Receita", "modelo": "Novidades",
                            "linha_assunto": "Receita", "texto": "Olá", "cta_texto": "Ver",
                            "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True)
        outra = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Outra", "modelo": "Novidades",
                                "linha_assunto": "Outra", "texto": "Olá", "cta_texto": "Ver",
                                "cta_url": "https://exemplo.invalid/a"}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Evento de Marketing", "campanha": outra.name, "email": "clicou@exemplo.invalid",
                        "tipo": "Clique", "quando": add_days(agora, -2)}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Evento de Marketing", "campanha": c.name, "email": "robo@exemplo.invalid",
                        "tipo": "Clique", "quando": add_days(agora, -1), "automatico": 1}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Evento de Marketing", "campanha": c.name, "email": "tarde@exemplo.invalid",
                        "tipo": "Clique", "quando": add_days(agora, -9)}).insert(ignore_permissions=True)
        base = {"estado": "processing", "total": 123.0, "total_sem_iva": 100.0, "reembolsado": 0, "criada": agora}
        # a ligação da campanha ganha ao clique noutra campanha
        a = receita.atribuir({**base, "cliente_email": "clicou@exemplo.invalid", "utm_source": "orbit",
                              "utm_campaign": c.name})
        self.assertEqual((a["mkt_campanha"], a["mkt_atribuicao"], a["mkt_valor"]), (c.name, "Ligação da campanha", 100.0))
        b = receita.atribuir({**base, "cliente_email": "CLICOU@exemplo.invalid", "utm_source": "google"})
        self.assertEqual((b["mkt_campanha"], b["mkt_atribuicao"]), (outra.name, "Clique nos 7 dias"))
        self.assertFalse(receita.atribuir({**base, "cliente_email": "robo@exemplo.invalid"})["mkt_atribuicao"])
        self.assertFalse(receita.atribuir({**base, "cliente_email": "tarde@exemplo.invalid"})["mkt_atribuicao"])
        # por pagar e anuladas valem zero; o reembolso tira-se em proporção
        self.assertEqual(receita.valor({**base, "estado": "pending"}), 0.0)
        self.assertEqual(receita.valor({**base, "estado": "cancelled", "paga_em": agora}), 0.0)
        self.assertEqual(receita.valor({**base, "reembolsado": 61.5}), 50.0)
        self._encomenda("loja-ensaio.invalid#1", **base, cliente_email="clicou@exemplo.invalid", **a)
        self._encomenda("loja-ensaio.invalid#2", **{**base, "total_sem_iva": 40.0}, cliente_email="x@exemplo.invalid",
                        **{**a, "mkt_valor": 40.0})
        self._encomenda("loja-ensaio.invalid#3", **{**base, "estado": "cancelled"}, cliente_email="y@exemplo.invalid", **a)
        r = receita.da_campanha(c.name)
        self.assertEqual((r["encomendas"], r["valor"]), (2, 140.0))
        self.assertGreaterEqual(receita.periodo(add_days(agora, -1))["valor"], 140.0)
        self.assertEqual(receita.por_origem("mkt_campanha")[c.name]["encomendas"], 2)
        self.assertEqual(receita.por_origem("mkt_campanha", add_days(agora, -1), add_days(agora, 1))[c.name]["valor"], 140.0)
        self.assertNotIn(c.name, receita.por_origem("mkt_campanha", add_days(agora, 1)))
        from orbit.marketing import estatisticas
        self.assertEqual(estatisticas.resultados(c.name)["receita"]["valor"], 140.0)


class TestListasSeparadas(IntegrationTestCase):
    """29-11-2026: listas por marca e público; serviços e loja da mesma marca em listas diferentes."""

    def test_loja_da_referencia(self):
        from orbit.marketing.destinatarios import loja_da_referencia
        self.assertEqual(loja_da_referencia("stratechna.pt#217147"), "stratechna.pt")
        self.assertEqual(loja_da_referencia("Shopinox.EU#12"), "shopinox.eu")
        self.assertIsNone(loja_da_referencia("P-2026-0012"))
        self.assertIsNone(loja_da_referencia(None))

    def test_listas_de_uma_marca_com_loja(self):
        from orbit.marketing import listas
        ds = listas.definicoes("Stratechna", ["stratechna.pt"])
        nomes = [d["nome"] for d in ds]
        self.assertEqual(nomes, ["Stratechna · Clientes", "Stratechna · Compradores stratechna.pt",
                                 "Stratechna · Contactos profissionais", "Stratechna · Newsletter"])
        for d in ds:
            self.assertEqual(d["regras"][0], {"regra": "É da marca", "valor": "Stratechna", "negar": 0})
        prof = ds[2]["regras"]
        self.assertIn({"regra": "Cliente fora da loja", "valor": "", "negar": 1}, prof)
        self.assertIn({"regra": "Comprou na loja", "valor": "", "negar": 1}, prof)

    def test_sem_marcas_sem_prefixo(self):
        from orbit.marketing import listas
        ds = listas.definicoes(None, [])
        self.assertEqual([d["nome"] for d in ds], ["Clientes", "Contactos profissionais", "Newsletter"])
        self.assertFalse(any(r["regra"] == "É da marca" for d in ds for r in d["regras"]))


def _produto_loja(i, promo=False, imagem=True):
    """Um produto como a API Store do WooCommerce o devolve."""
    return {"id": i, "name": f"Produto {i}", "permalink": f"https://loja.invalid/p/{i}",
            "images": [{"src": f"https://loja.invalid/i/{i}.jpg"}] if imagem else [],
            "on_sale": promo, "short_description": "<p>Uma frase.</p>",
            "prices": {"currency_minor_unit": 2, "regular_price": "10000", "price": "8000" if promo else "10000"}}


class TestEditorNewsletters(IntegrationTestCase):
    """F1/F1b do editor de arrastar (03-12-2026): modo de edição e blocos com produtos da loja."""

    def setUp(self):
        frappe.set_user("Administrator")

    def test_modo_de_edicao_so_na_tela(self):
        k = {"modelo": "relacao", "blocos": [{"tipo": "Título", "titulo": "Olá"}, {"tipo": "Texto", "texto": "Corpo"}]}
        args = dict(ir=lambda u: u or "#", remover="#", motivo="m", legal_texto="L")
        edicao = modelos.gerar(k, {}, edicao=True, **args)
        normal = modelos.gerar(k, {}, **args)
        for marca in ("ob ob-0", "ob ob-1", "ob-cab", "ob-rod"):
            self.assertIn(marca, edicao)
        self.assertNotIn("ob-0", normal)
        self.assertNotIn("ob-rod", normal)

    def test_normalizar_produto_da_loja(self):
        from orbit.marketing import loja_produtos
        p = loja_produtos.normalizar(_produto_loja(7, promo=True))
        self.assertEqual(p["preco"], "80,00 €")
        self.assertEqual(p["preco_antigo"], "100,00 €")
        self.assertEqual(p["etiqueta"], "−20%")
        self.assertEqual(p["descricao"], "Uma frase.")
        self.assertIsNone(loja_produtos.normalizar(_produto_loja(8, imagem=False)))

    def test_blocos_da_loja_sem_repetir_e_fixados(self):
        from unittest.mock import patch

        from orbit.marketing import loja_produtos
        loja = [_produto_loja(i) for i in range(1, 9)] + [_produto_loja(99, imagem=False)]
        canal = frappe._dict(name="Loja", url="https://loja.invalid", marca=None)
        blocos = [{"tipo": "Produto em destaque", "produtos_fonte": "Novidades"},
                  {"tipo": "Produtos", "produtos_fonte": "Novidades", "maximo": 3}]
        with patch.object(loja_produtos, "_ler", return_value=loja), patch.object(loja_produtos, "canal", return_value=canal):
            c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Loja", "modelo": "Novidades",
                                "linha_assunto": "Novidades", "texto": "t", "blocos": blocos})
            html = mensagem.compor(c, {"nome": "Ana", "mkt_base_legal": "consentimento"})["html"]
            # o destaque leva o 1.º; a grelha começa no 2.º e não o repete
            for n in (2, 3, 4):
                self.assertIn(f"Produto {n}", html)
            self.assertNotIn("Produto 5", html)
            self.assertNotIn("Produto 99", html)
            c.insert()
            avisos = loja_produtos.fixar(c)
        self.assertEqual(avisos, [])
        c.reload()
        fixados = frappe.parse_json(c.blocos[1].produtos_fixados)
        self.assertEqual(fixados[0]["url"], "https://loja.invalid/p/1")
        # depois de aprovada, a lista fixada manda (a loja já não é lida)
        with patch.object(loja_produtos, "_ler", side_effect=AssertionError("não devia ler a loja")):
            self.assertEqual(loja_produtos.do_bloco(c.blocos[1].as_dict(), None, "Aprovada")[0]["id"], 1)
        # e o que não é da loja segue a montra, como sempre
        self.assertIsNone(loja_produtos.do_bloco({"tipo": "Produtos", "produtos_fonte": "Montra da campanha"}, None, None))

    def test_bloco_sem_produtos_avisa_no_editor(self):
        from unittest.mock import patch

        from orbit.marketing import editor, loja_produtos
        with patch.object(loja_produtos, "_ler", return_value=[]), \
                patch.object(loja_produtos, "canal", return_value=frappe._dict(name="L", url="https://loja.invalid", marca=None)):
            r = editor.desenhar({"modelo": "Novidades", "linha_assunto": "A", "texto": "t",
                                 "blocos": [{"tipo": "Texto", "texto": "Olá"},
                                            {"tipo": "Produtos", "produtos_fonte": "Em promoção"}]})
        self.assertIn('ob-0', r["html"])
        self.assertTrue(any("bloco 2" in a for a in r["avisos"]))
        self.assertLess(r["kb"], 80)

    def test_catalogo_do_editor(self):
        from orbit.marketing import editor
        cat = editor.catalogo()
        self.assertIn("Produtos", cat["tipos"])
        campos = {c["campo"]: c for c in cat["campos"]}
        self.assertIn("Título", campos["titulo"]["tipos"])
        # a loja só aparece com uma origem da loja: a condição completa vai para o editor
        self.assertIsNone(campos["loja"]["tipos"])
        self.assertIn("produtos_fonte", campos["loja"]["condicao"])
        self.assertNotIn("produtos_fixados", campos)
        for tipo in cat["por_omissao"]:
            self.assertIn(tipo, cat["tipos"])
        for s in cat["seccoes"]:
            for t in s["blocos"]:
                # F2: um bloco da secção é o nome do tipo ou {"tipo": …, campos próprios}
                self.assertIn(t["tipo"] if isinstance(t, dict) else t, cat["tipos"], s["nome"])


class TestEditorF2(IntegrationTestCase):
    """F2 do editor (04-12-2026): estilo por bloco, cabeçalho/rodapé como blocos e blocos novos."""

    IDENT = {"nome": "Marca", "cores": {"primaria": "#0b3d5c", "acento": "#e3a21a"},
             "redes": {"facebook": "https://facebook.com/m", "tiktok": "https://tiktok.com/@m"},
             "contactos": {"site": "https://marca.pt"}}
    ARGS = dict(ir=lambda u: u or "#", remover="#", motivo="m", legal_texto="Marca, NIF 1")

    def setUp(self):
        frappe.set_user("Administrator")

    def _gerar(self, blocos, **kw):
        return modelos.gerar({"modelo": "relacao", "blocos": blocos}, self.IDENT, **{**self.ARGS, **kw})

    def test_campanha_antiga_igual(self):
        b = [{"tipo": "Título", "titulo": "Olá"}, {"tipo": "Texto", "texto": "Corpo"}]
        self.assertNotIn("ob-esc", self._gerar(b).split("</style>")[-1])

    def test_fundo_da_marca_e_texto_claro(self):
        h = self._gerar([{"tipo": "Título", "titulo": "Olá", "fundo": "Marca"}])
        self.assertIn("#0b3d5c", h)
        self.assertIn("color:#ffffff", h.replace(" ", ""))

    def test_blocos_com_cartoes_so_em_fundos_claros(self):
        t = modelos._Tema(self.IDENT)
        self.assertEqual(modelos._cor_do_fundo(t, {"tipo": "Produtos", "fundo": "Escuro"}), t.suave)
        self.assertEqual(modelos._cor_do_fundo(t, {"tipo": "Texto", "fundo": "Escuro"}), t.escuro)

    def test_espaco_e_esconder(self):
        h = self._gerar([{"tipo": "Texto", "texto": "a", "espaco_cima": "Grande", "esconder_em": "No telemóvel"},
                         {"tipo": "Texto", "texto": "b", "esconder_em": "No computador"}])
        self.assertIn("ob-esc-tel", h)
        self.assertIn("ob-esc-pc", h)
        self.assertIn("height:48px", h.replace(" ", ""))

    def test_cabecalho_e_rodape_como_blocos(self):
        b = [{"tipo": "Texto", "texto": "a"},
             {"tipo": "Cabeçalho", "variante": "Logótipo e ligações", "ligacoes": "Loja | https://marca.pt/loja"},
             {"tipo": "Rodapé", "variante": "Compacto"}]
        h = self._gerar(b)
        self.assertIn("marca.pt/loja", h)
        e = self._gerar(b, edicao=True)
        self.assertIn("ob-cab ob ob-1", e)
        self.assertIn("ob-rod ob ob-2", e)
        self.assertIn("https://marca.pt/loja", modelos.ligacoes({"blocos": b}))

    def test_blocos_novos(self):
        b = [{"tipo": "Dois botões", "botao_texto": "Comprar", "url": "https://m.pt/c", "botao_texto_2": "Saber",
              "url_2": "https://m.pt/s"},
             {"tipo": "Duas colunas", "titulo": "A", "texto": "a", "titulo_2": "B", "texto_2": "b"},
             {"tipo": "Vídeo", "url": "https://youtu.be/dQw4w9WgXcQ"},
             {"tipo": "Redes sociais", "variante": "Ícones"}]
        h = self._gerar(b, edicao=True)
        for i in range(4):
            self.assertTrue(f'ob-{i}"' in h or f"ob-{i} " in h, b[i]["tipo"])
        self.assertIn("img.youtube.com/vi/dQw4w9WgXcQ", h)
        self.assertIn("tiktok.com/@m", h)
        self.assertIn("https://m.pt/s", modelos.ligacoes({"blocos": b}))
        self.assertEqual(modelos._id_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3"), "dQw4w9WgXcQ")

    def test_catalogo_traz_variantes_e_seccoes(self):
        from orbit.marketing import editor
        c = editor.catalogo()
        for tipo in ("Dois botões", "Duas colunas", "Vídeo", "Redes sociais", "Cabeçalho", "Rodapé"):
            self.assertIn(tipo, c["tipos"])
        self.assertIn("Faixa da marca", c["variantes"]["Cabeçalho"])
        self.assertGreaterEqual(len(c["seccoes"]), 15)
        self.assertTrue(any(x["grupo"] == "Estilo" for x in c["campos"]))
        for s in c["seccoes"]:
            for b in s["blocos"]:
                self.assertIn(b if isinstance(b, str) else b["tipo"], c["tipos"])


class TestEditorF3(IntegrationTestCase):
    """F3 do editor (04-12-2026): escrever no próprio email, texto com formatação mínima e {{nome|Cliente}}."""

    def test_saneador(self):
        from orbit.marketing import rico
        self.assertEqual(rico.limpar("<strong>a</strong> <em>b</em>"), "<b>a</b> <i>b</i>")
        self.assertEqual(rico.limpar('<a href="javascript:alert(1)">x</a>'), "x")
        self.assertEqual(rico.limpar("<script>mal()</script>ok"), "ok")
        self.assertEqual(rico.limpar('<img src=x onerror=1>a < b & c'), "a &lt; b &amp; c")
        self.assertEqual(rico.limpar("<b>aberto"), "<b>aberto</b>")
        self.assertEqual(rico.limpar("um<br>dois"), "um\ndois")
        self.assertIn('href="https://x.pt/a"', rico.limpar('<a href="https://x.pt/a" onclick="y">ver</a>'))
        self.assertNotIn("onclick", rico.limpar('<a href="https://x.pt/a" onclick="y">ver</a>'))
        self.assertEqual(rico.ligacoes('ver <a href="https://x.pt/a">aqui</a>'), ["https://x.pt/a"])

    def test_texto_rico_no_email_e_ligacao_medida(self):
        b = [{"tipo": "Texto", "texto": 'Olá <b>forte</b> e <a href="https://m.pt/x">ligação</a>'}]
        k = {"modelo": "relacao", "blocos": b}
        self.assertIn("https://m.pt/x", modelos.ligacoes(k))
        h = modelos.gerar(k, {}, ir=lambda u: "https://medido/" + str(len(u)), remover="#", motivo="m", legal_texto="L")
        self.assertIn("<b>forte</b>", h)
        self.assertIn("https://medido/14", h)

    def test_marcas_so_na_tela(self):
        b = [{"tipo": "Título", "titulo": "Olá"}, {"tipo": "Texto", "texto": "Um\n\nDois"},
             {"tipo": "Botão", "botao_texto": "Ir", "url": "https://m.pt"}]
        args = dict(ir=lambda u: u or "#", remover="#", motivo="m", legal_texto="L")
        e = modelos.gerar({"modelo": "relacao", "blocos": b}, {}, edicao=True, **args)
        for marca in ('data-campo="0:titulo"', 'data-campo="1:texto:0"', 'data-campo="1:texto:1"', 'data-campo="2:botao_texto"'):
            self.assertIn(marca, e)
        self.assertNotIn("\ue000", e)
        self.assertNotIn('="<span', e)
        n = modelos.gerar({"modelo": "relacao", "blocos": b}, {}, **args)
        self.assertNotIn("data-campo", n)

    def test_nome_com_valor_por_omissao(self):
        from orbit.marketing.mensagem import _pessoal
        self.assertEqual(_pessoal("Olá {{nome|Cliente}}!", {"nome": ""}), "Olá Cliente!")
        self.assertEqual(_pessoal("Olá {{ nome | Cliente }}!", {"nome": "Ana"}), "Olá Ana!")
        self.assertEqual(_pessoal("Olá {{nome}}!", {"nome": "Ana"}), "Olá Ana!")
        self.assertEqual(_pessoal("Olá {{nome}}!", {}), "Olá !")


class TestEditorF4(IntegrationTestCase):
    """F4 do editor (04-12-2026): bloco de código só da equipa, texto alternativo e «Editar» que desfaz o modelo."""

    def setUp(self):
        frappe.set_user("Administrator")

    def test_codigo_limpo(self):
        from orbit.marketing import rico
        h = rico.codigo('<table><tr><td onclick="x" style="color:red">ok</td></tr></table><script>a()</script>'
                        '<a href="javascript:x">l</a><iframe src="https://x"></iframe>')
        self.assertIn('<td style="color:red">ok</td>', h)
        for mau in ("onclick", "script", "javascript", "iframe"):
            self.assertNotIn(mau, h)

    def test_codigo_e_alt_no_email(self):
        b = [{"tipo": "Código HTML", "codigo": "<p>Olá <u>código</u></p>"},
             {"tipo": "Imagem", "imagem": "https://x.pt/a.jpg", "alt": "Uma cozinha"}]
        h = modelos.gerar({"modelo": "relacao", "blocos": b}, {}, ir=lambda u: u or "#", remover="#", motivo="m", legal_texto="L")
        self.assertIn("<u>código</u>", h)
        self.assertIn('alt="Uma cozinha"', h)

    def test_montar_ao_editar(self):
        from orbit.marketing import editor
        doc = {"titulo": "x", "modelo": "Novidades", "titulo_email": "Chegou", "texto": "Um\n\nDois",
               "cta_texto": "Ver", "cta_url": "https://m.pt"}
        blocos = editor.montar(frappe.as_json(doc))
        self.assertEqual(blocos[0]["tipo"], "Título")
        self.assertIn("Chegou", [b.get("titulo") for b in blocos])

    def test_guardados(self):
        from orbit.marketing import editor
        g = editor.guardar("Secção de ensaio", "Secção", None, frappe.as_json([{"tipo": "Título", "titulo": "Olá", "produtos_fixados": "[1]"}]))
        try:
            achado = [x for x in editor.guardados() if x["name"] == g["name"]]
            b = achado[0]["blocos"]
            self.assertEqual((len(b), b[0]["tipo"], b[0]["titulo"]), (1, "Título", "Olá"))
            self.assertNotIn("produtos_fixados", b[0])
        finally:
            editor.apagar_guardado(g["name"])
        self.assertFalse(frappe.db.exists("Modelo de Email", g["name"]))

    def test_verificar(self):
        from orbit.marketing import verificar
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "V", "modelo": "Novidades",
                            "linha_assunto": "GRÁTIS GRÁTIS GRÁTIS!!", "blocos": [
                                {"tipo": "Imagem", "imagem": "https://x.pt/a.jpg"},
                                {"tipo": "Botão", "botao_texto": "Ver", "cor_botao": "#7a7a7a"}]})
        textos = " ".join(x["texto"] for x in verificar.avaliar(c, ligacoes=False))
        for esperado in ("texto alternativo", "contraste", "maiúsculas", "exclamação", "«grátis»", "pré-cabeçalho", "não tem endereço"):
            self.assertIn(esperado, textos)

    def test_de_e_responder_pela_marca(self):
        # 04-12-2026: a MKT-2026-00001 saiu «Marketing (relay)» e com Reply-To mb@mbontime.pt (o das Definições)
        from orbit.marketing import envio
        d = frappe._dict(responder_para="geral@definicoes.pt")
        c = frappe._dict(marca=None, dominio=None, remetente=None)
        orig_r, orig_i = envio.remetente, envio.mensagem.identidade
        try:
            envio.remetente = lambda *a, **k: "marketing@marca.pt"
            envio.mensagem.identidade = lambda *a, **k: {"nome": "Marca X", "contactos": {"email": "info@marca.pt"}}
            self.assertEqual(envio.de_e_responder(c, d), ("Marca X <marketing@marca.pt>", "info@marca.pt"))
            envio.mensagem.identidade = lambda *a, **k: {"nome": "", "contactos": {}}
            self.assertEqual(envio.de_e_responder(c, d), ("marketing@marca.pt", "geral@definicoes.pt"))
        finally:
            envio.remetente, envio.mensagem.identidade = orig_r, orig_i

    def test_spam_so_no_texto_visivel(self):
        # 04-12-2026: o «100%» do CSS dos emails (text-size-adjust, larguras) dava sempre aviso
        from orbit.marketing import verificar
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "S", "modelo": "Novidades", "linha_assunto": "Olá",
                            "pre_cabecalho": "Novidades", "blocos": [{"tipo": "Texto", "texto": "Uma mensagem simples."}]})
        r = verificar.avaliar(c, ligacoes=False)
        self.assertFalse(any("spam castigam" in x["texto"] for x in r), r)
        c.blocos[0].texto = "A entrega é urgente."
        c.linha_assunto = "Grátis"
        aviso = [x for x in verificar.avaliar(c, ligacoes=False) if x["texto"].startswith("Palavras")][0]
        self.assertIn("«grátis» (no assunto)", aviso["texto"])
        self.assertEqual(aviso["palavras"], ["urgente"])
        self.assertEqual(verificar.palavras_spam("x", "Grátis", '<div style="display:none">Grátis</div><p>Olá</p>'),
                         {"grátis": ["no pré-cabeçalho"]})

    def test_versoes(self):
        from orbit.marketing import editor
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "Versões", "modelo": "Novidades", "linha_assunto": "x",
                            "blocos": [{"tipo": "Título", "titulo": "Primeiro"}]}).insert()
        try:
            c.blocos[0].titulo = "Segundo"; c.save()
            c.save()   # sem mudança nos blocos: não deixa versão
            vs = editor.versoes(c.name)
            self.assertEqual(len(vs), 1)
            self.assertEqual(editor.versao(vs[0]["name"])[0]["titulo"], "Primeiro")
        finally:
            c.delete()
        self.assertFalse(frappe.db.exists("Versao de Campanha", {"campanha": c.name}))


class TestEditorF5(IntegrationTestCase):
    """F5 do editor (04-12-2026): o que muda por pessoa fica no envio e o email segue-o."""

    def setUp(self):
        frappe.set_user("Administrator")

    def test_blocos_ocultos_e_produtos_por_pessoa(self):
        c = frappe.get_doc({"doctype": "Campanha de Marketing", "titulo": "P", "modelo": "Novidades", "linha_assunto": "x",
                            "blocos": [{"tipo": "Título", "titulo": "Para todos"},
                                       {"tipo": "Título", "titulo": "Só para alguns"},
                                       {"tipo": "Produtos", "produtos_fonte": "Para cada pessoa"}]}).insert()
        try:
            b = c.blocos
            k = mensagem.conteudo(c, {"ocultos": [b[1].name],
                                      "produtos_bloco": {b[2].name: [{"id": 1, "nome": "Caneca", "url": "https://loja.pt/caneca",
                                                                      "imagem": "https://loja.pt/c.jpg", "preco": "5,00 €"}]}})
            self.assertEqual([x.get("titulo") for x in k["blocos"] if x["tipo"] == "Título"], ["Para todos"])
            self.assertIn("https://loja.pt/caneca", modelos.ligacoes(k))
        finally:
            c.delete()


class TestPropostasEmPreparacao(IntegrationTestCase):
    """F1c (03-12-2026): a proposta da IA nasce no Orbit «Em preparação», invisível ao cliente, e é promovida pela
    entrega do portal sem perder o que a Stratechna paginou."""

    PEDIDO = {"portal_ref": "portal-prep-1", "titulo": "Dezembro 1/2", "modelo": "Novidades",
              "linha_assunto": "Novidades de Dezembro", "titulo_email": "O que chegou", "texto": "Primeiro.\n\nSegundo.",
              "cta_texto": "Ver a loja", "cta_url": "https://loja.invalid", "segmentos": ["Todos"],
              "produtos": [{"nome": "P1", "preco": "10 €", "url": "https://loja.invalid/p1", "imagem": "https://loja.invalid/1.jpg"}]}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not frappe.db.exists("Segmento de Marketing", "Todos"):
            frappe.get_doc({"doctype": "Segmento de Marketing", "nome": "Todos"}).insert()
        frappe.db.commit()

    def setUp(self):
        frappe.set_user("Administrator")
        self._antes = frappe.conf.get("orbit_editor_email")
        frappe.conf.orbit_editor_email = 1

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.conf.orbit_editor_email = self._antes

    def test_sem_editor_segue_o_caminho_antigo(self):
        from orbit.marketing import ponte
        frappe.conf.orbit_editor_email = 0
        r = ponte.preparar({**self.PEDIDO, "portal_ref": "portal-prep-sem"})
        self.assertFalse(r["ok"])
        self.assertTrue(r["sem_editor"])
        self.assertFalse(frappe.db.exists("Campanha de Marketing", {"portal_ref": "portal-prep-sem"}))

    def test_nasce_em_preparacao_com_blocos_e_e_promovida(self):
        from orbit.marketing import ponte
        r = ponte.preparar(self.PEDIDO)
        self.assertTrue(r["ok"], r)
        self.assertIn("/orbit?app=marketing#/erp/", r["url"])
        c = frappe.get_doc("Campanha de Marketing", r["nome"])
        self.assertEqual((c.estado, c.origem), ("Em preparação", "Portal"))
        self.assertIn("Produtos", [b.tipo for b in c.blocos])   # montada a partir do modelo
        # repetir não cria outra; a Stratechna edita (em preparação grava-se como num rascunho)
        self.assertTrue(ponte.preparar(self.PEDIDO)["repetido"])
        c.append("blocos", {"tipo": "Separador"})
        c.blocos[0].titulo = "Título paginado à mão"
        c.save()
        # a IA reescreve: o texto entra nos blocos que existem, o separador acrescentado fica
        r2 = ponte.preparar({**self.PEDIDO, "substituir": 1, "titulo_email": "Título novo da IA",
                             "texto": "Texto novo."})
        c.reload()
        self.assertEqual(r2["nome"], c.name)
        self.assertEqual(c.blocos[0].titulo, "Título novo da IA")
        self.assertEqual(c.blocos[-1].tipo, "Separador")
        p = ponte.previsualizar({"portal_ref": "portal-prep-1"})
        self.assertIn("Título novo da IA", p["html"])
        # fora dos resultados (o portal mostra-os ao cliente)
        self.assertNotIn("portal-prep-1", [x.portal_ref for x in ponte.resultados({})["campanhas"]])
        # a entrega do portal promove a mesma campanha, sem tocar no conteúdo
        e = ponte.campanha({**self.PEDIDO, "titulo_email": "IGNORADO", "aprovada_pelo_cliente": "cliente@exemplo.invalid",
                            "agendar_para": str(add_to_date(now_datetime(), days=3))})
        self.assertTrue(e["ok"], e)
        self.assertEqual(e["nome"], c.name)
        c.reload()
        self.assertEqual(c.estado, "Aprovada")
        self.assertEqual(c.blocos[0].titulo, "Título novo da IA")
        self.assertEqual([s.segmento for s in c.segmentos], ["Todos"])
        self.assertEqual(frappe.db.count("Campanha de Marketing", {"portal_ref": "portal-prep-1"}), 1)

    def test_invisivel_ao_cliente(self):
        from orbit.marketing import ponte, preparacao
        r = ponte.preparar({**self.PEDIDO, "portal_ref": "portal-prep-2"})
        c = frappe.get_doc("Campanha de Marketing", r["nome"])
        self.assertTrue(preparacao.pode(c, "read", "Administrator"))
        self.assertTrue(preparacao.pode(c, "read", "suporte@stratechna.pt"))
        self.assertFalse(preparacao.pode(c, "read", "gestora@cliente.invalid"))
        self.assertEqual(preparacao.condicao("suporte@stratechna.pt"), "")
        self.assertIn("Em preparação", preparacao.condicao("gestora@cliente.invalid"))
        outra = frappe._dict(estado="Para aprovação")
        self.assertTrue(preparacao.pode(outra, "read", "gestora@cliente.invalid"))
        # cancelar no portal cancela cá
        self.assertEqual(ponte.cancelar_preparacao({"portal_ref": "portal-prep-2"})["estado"], "Cancelada")

    def test_encher_por_tipo(self):
        from orbit.marketing import ponte
        antes = [{"tipo": "Título", "titulo": "A"}, {"tipo": "Produtos", "produtos_fonte": "Novidades"},
                 {"tipo": "Título", "titulo": "B"}, {"tipo": "Botão", "botao_texto": "x", "url": "u"}]
        novos = [{"tipo": "Título", "titulo": "A2"}, {"tipo": "Texto", "texto": "t"}, {"tipo": "Botão", "botao_texto": "y"}]
        saida = ponte.encher(antes, novos)
        self.assertEqual([b.get("titulo") for b in saida], ["A2", None, "B", None])
        self.assertEqual(saida[1], antes[1])
        self.assertEqual((saida[3]["botao_texto"], saida[3]["url"]), ("y", "u"))
