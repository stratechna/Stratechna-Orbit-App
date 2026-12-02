"""Nome de uma pessoa a partir do endereço de email (auditoria #5, 02-12-2026).

Usado pelos importadores de clientes (ZSFact/ZoneSoft, Sage, …) e pela correcção dos contactos já importados, para que
a mesma regra valha nas importações que se repetirem. Sem Frappe: testa-se sozinho.

Regra (pedido da Stratechna, 2.ª ronda da auditoria):
- **evidente** — todas as partes são nomes próprios ou apelidos conhecidos: o nome é separado e acentuado
  («brunogaspar@» → «Bruno Gaspar», «joao.silva@» → «João Silva», «ana@» → «Ana»);
- **função** — o endereço é de uma função ou de um departamento (hello@, economato@, tesouraria@, manager@…):
  «Contacto — <empresa>» com a etiqueta «nome por confirmar»;
- **por confirmar** — o resto (iniciais, lugares, nomes de negócio, palavras que não se reconhecem): fica o melhor
  nome possível e a etiqueta «nome por confirmar».
"""
from __future__ import annotations

import re
import unicodedata

ETIQUETA_POR_CONFIRMAR = "nome por confirmar"

_PROPRIOS = """
Abel Abílio Ada Adelaide Adélia Adelino Adolfo Adriana Adriano Afonso Agostinho Alberto Albino Alda Aldina Alejandro
Alexandra Alexandre Alfredo Alice Alina Almerinda Álvaro Amália Amélia Américo Ana Anabela André Andrea Andreia Ângela
Ângelo Anselmo Antónia António Armando Armindo Arminda Artur Augusta Augusto Aurora Bárbara Beatriz Belmiro Benedita
Bernardo Bernardete Bruna Bruno Camila Cândida Carla Carlos Carmen Carolina Caroline Catarina Cecília Célia Célio César
Cláudia Cláudio Clara Clement Cristiana Cristina Cristiano Custódio Daniel Daniela David Débora Diana Diego Dinis Diogo
Domingos Dora Duarte Duarte Edgar Edite Eduarda Eduardo Elisa Elisabete Elsa Emanuel Emília Enrique Eugénia Eugénio
Eva Fábio Fátima Federico Fernanda Fernando Filipa Filipe Flávia Flávio Florbela Francisca Francisco Frederico Gabriel
Gabriela Gaspar Gil Gilberto Gisela Gonçalo Graça Guilherme Gustavo Hélder Helena Hélio Henrique Hugo Humberto Inês
Isabel Isaura Ivo Jack Jaime Janaína Joana Joaquim Joaquina João Joel Jorge José Josefa Josué Júlia Juliana Júlio
Justin Laura Leandro Leonor Liliana Lina Lourdes Lúcia Luciana Lucas Luís Luísa Madalena Mafalda Manuel Manuela
Marcelo Márcia Marco Marcos Marcus Margaret Margarida Maria Mariana Marina Mário Marisa Marta Martim Mateus Matilde
Maurício Maurizio Mel Michelle Miguel Milena Mónica Natália Nélson Nuno Octávio Olga Olívia Óscar Patrícia Paula Paulo
Pedro Rafael Rafaela Raquel Raul Renata Renato Ricardo Rita Roberto Rodrigo Rogério Rolando Rosa Rosário Rui Rute Sabrina
Salomé Salvador Samuel Sandra Sara Sebastião Sérgio Sílvia Silvino Simão Simone Sofia Sónia Susana Tânia Tatiana Teresa
Tiago Tomás Valter Vanda Vanessa Vasco Vera Verónica Vicente Victor Vítor Vitória Viviana Wilson Xavier Zélia
Lígia Leila Nádia Samanta Rúben Irene Teresa Mara Moisés Américo Acácio Débora Ivone Iolanda Gonçalo Luana Valéria
"""
_APELIDOS = """
Abreu Afonso Aguiar Albuquerque Alexandre Almeida Alves Amaral Amorim Andrade Antunes Araújo Arruda Ascensão Assunção
Azevedo Baptista Barbosa Barros Bastos Batista Beirão Belo Bengaló Bento Bernardes Bessa Borges Botelho Branco Brandão
Brás Brito Cabral Caetano Calado Caldeira Campos Cândido Cardoso Carneiro Carreira Carrilho Carvalho Casimiro Castro
Cavaco Coelho Correia Costa Couto Cruz Cunha Dias Domingues Duarte Durão Esteves Faria Farinha Felix Fernandes Ferraz
Ferreira Figueiredo Fonseca Fontes Franco Freitas Frade Gaspar Gil Godinho Gomes Gonçalves Graça Guerra Guerreiro
Henriques Jesus Jorge Leal Leite Lima Lobo Lopes Lourenço Loureiro Macedo Machado Magalhães Maia Malheiro Marques
Martins Mártires Matias Matos Medeiros Meireles Melo Mendes Mesquita Miranda Mirante Monteiro Morais Moreira Mota Moura
Nascimento Neto Neves Nogueira Noronha Nunes Oliveira Pacheco Paiva Palma Pardal Patrício Paulino Paz Pedrosa Peixoto
Pereira Pestana Pimenta Pimentel Pinheiro Pinto Pires Prata Puga Quaresma Queirós Ramos Raposo Rebelo Reis Ribeiro
Rocha Rodrigues Rosa Sá Salgado Sampaio Santos Sardinha Seabra Serra Silva Simões Soares Sousa Tavares Teixeira Tojal
Torres Valente Vasconcelos Vaz Veiga Velho Ventura Viana Vicente Vieira Vilela Xavier
Agrela Areias Bandeira Barata Barreiros Braz Brás Chaves Coutinho Fróis Garcia Julião Junqueira Moisés Plácido
Prazeres Rosado Serafim Valadas Lobão Centeio Cordeiro Diniz Estrela Galvão Lacerda Leitão Lemos Lucas Marinho Mourão
Paixão Pais Penha Quintas Rato Resende Salvador Seixas Serrano Sobral Tomé Trindade Varela Aragão Arez Bessone
"""
# endereços de função ou de departamento — nunca são o nome de uma pessoa
_FUNCOES = """
admin administracao administrativo armazem assistencia associacao atendimento bookings caixa comercial compras
contabilidade contact contacto contactos cozinha dir direccao direcao direction direxecutivo economato educacao
encomendas eventos events faturacao facturacao financeiro financeira fornecedores geral gerencia gestao gmbh hello
hotel info lab loja lda mail manager marketing office ola orders qualidade recepcao rececao reservas restaurante sales
secretaria social staff suporte support team tesouraria vendas mkt rh hr
"""


def _sem_acentos(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn").lower()


PROPRIOS = {_sem_acentos(n): n for n in _PROPRIOS.split()}
APELIDOS = {_sem_acentos(n): n for n in _APELIDOS.split()}
FUNCOES = set(_FUNCOES.split())
_CONHECIDOS = {**APELIDOS, **PROPRIOS}
# palavras de função que também são apelidos: junto de um nome de pessoa contam como apelido por confirmar
AMBIGUAS = {"sales"}


def _partir(palavra: str, primeira: bool):
    """«brunogaspar» → ["Bruno", "Gaspar"] quando se parte toda em nomes conhecidos (mín. 3 letras cada); senão None."""
    w = _sem_acentos(palavra)
    if w in (PROPRIOS if primeira else _CONHECIDOS):
        return [(PROPRIOS if primeira else _CONHECIDOS)[w]]
    melhor = None
    for i in range(3, len(w) - 2):
        a, b = w[:i], w[i:]
        if a in (PROPRIOS if primeira else _CONHECIDOS):
            resto = _partir(b, False)
            if resto and (melhor is None or len(resto) + 1 < len(melhor)):
                melhor = [(PROPRIOS if primeira else _CONHECIDOS)[a]] + resto
    return melhor


def nome_do_email(email: str) -> dict:
    """{"tipo": "evidente"|"funcao"|"por_confirmar", "nomes": [...]} — "nomes" vazio na função."""
    loc = (email or "").split("@")[0].lower()
    partes = [p for p in re.split(r"[._\-+0-9]+", loc) if p]
    if not partes:
        return {"tipo": "por_confirmar", "nomes": []}
    funcao = [p for p in partes if _sem_acentos(p) in FUNCOES]
    pessoa = [p for p in partes if p not in funcao]
    if pessoa and any(p in AMBIGUAS for p in funcao):
        pessoa, funcao = [p for p in partes if p not in funcao or p in AMBIGUAS], [p for p in funcao if p not in AMBIGUAS]
    nomes, primeira = [], True
    for p in pessoa:
        if len(p) == 1 and p.isalpha():   # inicial: «m.joao.cardoso» → «M. João Cardoso»
            nomes.append(p.upper() + ".")
            continue
        parte = _partir(p, primeira=primeira) if p.isalpha() else None
        if not parte:
            nomes = None
            break
        nomes += parte
        primeira = False
    if nomes and any(not n.endswith(".") for n in nomes):   # a 1.ª parte que não é inicial é um nome próprio
        return {"tipo": "evidente", "nomes": nomes[:5]}
    if funcao:
        return {"tipo": "funcao", "nomes": []}
    # não evidente: o melhor nome possível, com maiúscula (letras soltas ficam de fora)
    melhor = [p.capitalize() for p in partes if p.isalpha() and len(p) >= 2][:3]
    return {"tipo": "por_confirmar", "nomes": melhor}


def nome_antigo_do_email(email: str, gratuito: bool) -> str:
    """O nome que o importador de 27-11 tirava do email (para saber se o nome de um contacto veio do email)."""
    loc = (email or "").split("@")[0]
    partes = [p for p in re.split(r"[._-]+", loc) if p.isalpha() and len(p) >= 2]
    if len(partes) >= 2:
        return " ".join(p.capitalize() for p in partes[:3])
    if len(partes) == 1 and 3 <= len(partes[0]) <= 12 and not gratuito:
        return partes[0].capitalize()
    return ""
