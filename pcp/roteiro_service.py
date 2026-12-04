"""
Logica principal do Roteirista de PCP: busca pedidos no Maxiprod por data de
entrega e monta:

- Roteiro de Cozinha: lanches a produzir, agregados por descricao (soma a
  quantidade de todos os pedidos do dia com o mesmo lanche) -- e o
  equivalente automatico do que a aba "Auxilio" da planilha do Diogo faz na
  mao (ex: `=287+60+49+422`).
- Roteiro de Montagem: por pedido/cliente, quantos kits de cada tipo montar,
  mais os itens de embalagem/combo (que nao entram no roteiro de cozinha).
- Resumo geral: total de lanches e total de kits do periodo.

COMO IDENTIFICAMOS O LANCHE DE VERDADE DENTRO DE CADA KIT (v2, 08/09/2026)
---------------------------------------------------------------------------
Primeira versao tentava adivinhar o lanche pelo TEXTO da descricao do item
do pedido (tirando o prefixo "KIT"). Isso quebrou na pratica: existem varios
produtos "nomeados" (ex: "Personalizado", "Sal & Doce Uva", "Bom e Barato")
onde o nome do kit e generico/repetido e NAO diz qual lanche tem dentro -- e
pior, o Diogo confirmou que EXISTEM produtos diferentes (ids diferentes,
codigos diferentes: KIT0001 x KIT0219) com a MESMA descricao "KIT Lanche
Personalizado" mas composicoes diferentes (um tem ate 2 lanches dentro).
Agrupar por texto misturaria esses dois errado.

A forma correta (confirmada via schema_maxiprod.json + investigar_composicao_
kit.py rodado pelo Diogo em 08/09/2026): cada produto no Maxiprod e um
"ItemOuGrupo" com um id proprio, e sua composicao/ficha-tecnica fica na query
"itensOuGruposDaEstruturaDoProduto" (filtrando por itemOuGrupoPaiId = id do
kit). Os itens filhos tem um "codigo" com prefixo que identifica o tipo:
    MONT... -> lanche montado (o que a cozinha produz)
    BEB...  -> bebida
    COM...  -> complemento seco
    FRU...  -> fruta
    EMB...  -> embalagem
Entao, pra cada item KIT do pedido, buscamos sua composicao pelo itemId (nao
pelo texto) e usamos os filhos com codigo "MONT..." como o(s) lanche(s) de
verdade -- multiplicando a quantidade do pedido pela quantidadeLiquida de
cada filho (normalmente 1, mas pode ser 2 num kit com dois lanches). Se um
kit nao tiver NENHUM filho "MONT..." (ex: kit snack, so bebida/complemento),
ele conta como kit pra montagem mas nao gera lanche nenhum pra cozinha.

Fallback: se a busca de composicao falhar (erro de rede, item sem
itensDoPedidoDeVenda.itemId, produto sem estrutura cadastrada) caimos pro
metodo antigo (texto da descricao, prefixo KIT/KITS removido) so pra aquele
item especifico, e marcamos pra revisao.

Itens "MONT..." vendidos avulsos (sem kit completo) continuam usando o
proprio texto da descricao (prefixo MONT/MONTS removido) -- sao produtos
atomicos, ja e o lanche em si, sem precisar de lookup de composicao.

ITENS SEM PREFIXO KIT/MONT MAS COM COMPOSICAO REAL (v3, 11/09/2026)
---------------------------------------------------------------------------
Pedido 4208 (ACM - Associacao Crista de Mocos de Sao Paulo, doacao/
institucional) tinha 800 kits que nao apareciam em lugar nenhum do roteiro.
Motivo: os itens desse pedido tem nome customizado, sem os prefixos KIT/
MONT ("Combo Caixinha Kraft Personalizada", "Baguete com Presunto e Queijo,
Suco Natural One 180 ml e Moranguete") -- entao caiam como "outro" (embalagem
avulsa) e nunca tinham a composicao consultada. Confirmado via
investigar_composicao_kit.py --id que o segundo item TEM uma composicao real
cadastrada (MONT+BEB+COM), identica a de um kit normal.

Correcao: itens classificados como "outro" tambem entram na busca de
composicao (Passo 1/2), mas so sao promovidos a kit de verdade (mesmo
_registrar_composicao usado pro "kit") quando a composicao tiver PELO MENOS
UM lanche (MONT) de verdade dentro. Ajuste feito ainda em 11/09/2026: a
primeira versao promovia qualquer item "outro" que tivesse QUALQUER
composicao cadastrada (mesmo so com COM/embalagem, sem nenhum MONT) -- isso
misturou itens de embalagem pura (ex: "Combo FlowPack Kraft", "Combo
Caixinha Kraft Personalizada", que tem uma composicao cadastrada mas sem
lanche nenhum) junto com os kits de verdade na tela de Montagem, quando
antes eles ficavam certinho em "Outros Itens". Um item "outro" so vira kit
quando realmente tiver um MONT na composicao (like o pedido 4208/ACM);
sem isso, continua em "outros itens" do jeito que sempre foi.

ITEM AVULSO COM NOME CUSTOMIZADO, SEM COMPOSICAO NENHUMA (v4, 11/09/2026)
---------------------------------------------------------------------------
Pedido 5333 (Federacao Paulista de Futebol): 2 itens tambem sumiam do
roteiro -- "Baguete Simples com Presunto e Mussarela" (110 un.) e "Banana"
(150 un.). Sao parecidos com o caso do pedido 4208 (nome customizado, sem
prefixo KIT/MONT no texto -> classificados como "outro"), MAS aqui a
diferenca e que esses itens NAO SAO kits que embrulham outra coisa -- eles
JA SAO o produto final (o proprio lanche, a propria fruta), entao nao tem
nenhum filho/composicao cadastrado (buscar_estrutura_produtos nao acha
nada pra eles). Isso fazia o item cair direto em "outros itens" junto com
embalagem de verdade, do mesmo jeito que caia antes da correcao do 4208.

Confirmado via investigar_pedido_detalhe.py (agora tambem mostra o CODIGO
PROPRIO cadastrado do item, nao so dos filhos): o "Baguete..." tem
codigo_proprio="MONT03810" e a "Banana" tem codigo_proprio="FRU002" -- ou
seja, sao um MONT e um FRU de verdade no cadastro, so que vendidos avulsos
com uma descricao comercial/institucional em vez do texto padrao "MONT..."/
"FRU...".

Correcao: quando um item "outro" nao tem nenhum MONT na composicao dos
filhos (ou nem tem filhos), a gente ainda checa o CODIGO PROPRIO do item
(nao dos filhos) via MaxiprodClient.buscar_itens_por_id. Se esse codigo
proprio comecar com MONT/FRU/BEB/COM, o item e somado direto no agregado
certo (cozinha/frutas/sucos/secos) com o proprio texto da descricao --
igual a um item "mont" avulso comum, sem passar pela tabela de Montagem
(nao e kit, nao tem o que montar). So quando o codigo proprio tambem nao
bater com nenhum desses prefixos (ex: EMB, ou item sem cadastro/erro na
busca) e que continua em "outros itens" como sempre.

CODIGO PROPRIO DO KIT NA TELA DE MONTAGEM (v5, 13/09/2026)
---------------------------------------------------------------------------
Pedido do Diogo: mostrar o codigo cadastrado do kit (ex: "KIT0113") junto
com o nome, na tabela "Roteiro de Montagem -- Kits (por pedido)" -- ajuda a
diferenciar kits com nome generico/repetido mas cadastros diferentes (ver
comentario mais acima sobre "KIT0001" x "KIT0219", ambos "Personalizado").
Como o codigo PROPRIO de cada item ja e buscado (buscar_itens_por_id, usado
pro caso do item avulso do pedido 5333), so precisou reaproveitar esse
mesmo lookup pra todo item "kit" (e pro "outro" promovido a kit) e guardar
em montagem_kits[i]["codigo_kit"] -- fica None quando o item nao tem itemId
ou nao foi encontrado no cadastro (cai no fallback por texto de qualquer
jeito, so sem o codigo pra mostrar).
"""
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

from .maxiprod_client import MaxiprodClient
from . import rotulo_service

# Ordem importa: precisa testar o prefixo PLURAL ("KITS"/"MONTS") antes do
# singular, senao "KITs Cafe da Manha..." vira "s Cafe da Manha..." (so as 3
# letras "KIT" seriam removidas, sobrando o "s" do plural grudado no texto --
# bug real encontrado nos dados de producao em 08/09/2026).
PREFIXOS_KIT = ("KITS", "KIT")
PREFIXOS_MONT = ("MONTS", "MONT")

CODIGO_PREFIXO_LANCHE = "MONT"

# Estado do pedido no Maxiprod (confirmado via investigar_estado_pedido.py em
# 08/09/2026): DIGITACAO (rascunho) / CANCELADO / AAPROVAR (aguardando
# aprovacao) / APROVADO / FATURADO / FATURADO_ENTREGA_FUTURA. O Roteirista de
# PCP so busca por data de entrega, sem checar isso -- por isso um pedido
# CANCELADO (ex: 5514) continuava aparecendo no roteiro. A partir de agora,
# so entram pedidos com estado APROVADO; os demais (inclusive FATURADO) ficam
# de fora e aparecem separados como "ignorados" pra conferencia.
ESTADO_APROVADO = "APROVADO"

# Fallback apenas: placeholder de pao/recheio nao preenchido no texto (sinal
# de "kit snack" quando a busca de composicao real nao estiver disponivel).
PADRAO_KIT_SEM_LANCHE = re.compile(r"#\s*(PA|RC)\d*", re.IGNORECASE)

# --- Identificacao do MODELO DE PAO, pra agrupar o roteiro de cozinha por
# pao (em vez de só por quantidade) -- pedido do Diogo em 08/09/2026: deixar
# "simples/simples/simples/integral/parmesão/parmesão" juntos, e nao
# espalhados pela lista.
#
# A ordem e as palavras-chave replicam exatamente a formula da coluna "Pão"
# que ja existe no template (Lançamento!N, ex: N5) -- que o proprio Diogo já
# usa/confia pra classificar cada linha. Duas adaptações em relação a
# formula do Excel (que continua intacta e funcionando do jeito dela):
#   1) comparação sem acento/maiúsculas, pra não cair em "Revisar" por causa
#      de uma variação de grafia na origem (ex: "Parmessão" vs "Parmesão").
#   2) "Baguete Parmesão" / "Integral" / "Multigrãos" / "Batata" continuam
#      exigindo a palavra "Baguete" logo antes (igual a formula original),
#      pra não confundir o modelo do pão com um recheio de mesmo nome (ex:
#      "Baguete Simples com Parmesão e Presunto" é pão SIMPLES com recheio
#      de parmesão -- não pão Parmesão).
_ORDEM_PAO_REGRAS = [
    ("Baguete Gergelim", "GERGELIM"),
    ("Baguete Coco", "COCO"),
    ("Baguete de Milho", "MILHO"),
    ("Baguete Simples", "SIMPLES"),
    ("Baguete Australiano", "AUSTRALIANO"),
    ("Baguete Parmesão", "BAGUETE PARMES"),
    ("Baguete Integral", "BAGUETE INTEGRAL"),
    ("Baguete Multigrãos", "BAGUETE MULTIGRA"),
    ("Baguete Batata", "BAGUETE BATATA"),
    # Adicionados em 14/10/2026 -- caiam em "Revisar" ate agora porque nao
    # tinham palavra-chave propria (reportado pelo Diogo: "Mini brioche e
    # paes veganos nao estao aparecendo" no Picking do Periodo).
    ("Mini Brioche", "MINI BRIOCHE"),
    ("Pão de Forma", "PAO DE FORMA"),
]
ORDEM_PAO = [nome for nome, _chave in _ORDEM_PAO_REGRAS] + ["Revisar"]


def _normalizar(texto: str) -> str:
    """Maiusculas e sem acento, pra comparação tolerante a grafia."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return texto.upper()


def identificar_pao(texto: str) -> str:
    """Devolve o modelo de pão (ex: 'Baguete Simples') a partir do texto do
    item, ou 'Revisar' se nenhuma palavra-chave bater (mesmo comportamento
    da formula do template quando não reconhece o pão)."""
    normalizado = _normalizar(texto)
    for nome, chave in _ORDEM_PAO_REGRAS:
        if chave in normalizado:
            return nome
    return "Revisar"


def agrupar_e_ordenar_cozinha(cozinha_agregado: dict):
    """Ordena os itens do roteiro de cozinha AGRUPADOS por modelo de pão
    (na mesma ordem das colunas do template), e dentro de cada grupo do
    maior pro menor volume. Devolve lista de dicts {item, quantidade, pao}."""
    def chave_ordenacao(item_qtd):
        texto, quantidade = item_qtd
        pao = identificar_pao(texto)
        indice_pao = ORDEM_PAO.index(pao)
        return (indice_pao, -quantidade, texto)

    itens_ordenados = sorted(cozinha_agregado.items(), key=chave_ordenacao)
    return [
        {"item": texto, "quantidade": quantidade, "pao": identificar_pao(texto)}
        for texto, quantidade in itens_ordenados
    ]


def _recheios_originais_do_lanche(texto_item: str):
    """Como rotulo_service.extrair_recheios, mas devolve o texto ORIGINAL de
    cada recheio (sem tirar acento/maiusculas) -- usado so pra montar o texto
    de exibicao do "Roteiro Casadinho" (ver agrupar_e_ordenar_casadinho). O
    agrupamento em si usa a versao normalizada (rotulo_service.
    _normalizar_recheio), pra "Muçarela e Peito de Peru" e "Peito de Peru e
    Mussarela" cairem na mesma linha."""
    partes = re.split(r"\bcom\b", texto_item or "", maxsplit=1, flags=re.IGNORECASE)
    if len(partes) < 2:
        return []
    recheios_texto = re.sub(r"\s+e\s+", ",", partes[1], flags=re.IGNORECASE)
    return [r.strip() for r in recheios_texto.split(",") if r.strip()]


def agrupar_e_ordenar_casadinho(cozinha_agregado: dict):
    """Monta o "Roteiro Casadinho" (pedido do Diogo, 20/10/2026): agrupa os
    lanches do roteiro de cozinha SO pela combinacao de recheios, ignorando
    completamente o pao, somando a quantidade de todos os lanches com os
    mesmos dois recheios -- mesmo que apareçam em ordem trocada no texto
    original (ex: "Mussarela e Peito de Peru" e "Peito de Peru e Mussarela"
    caem juntos, numa unica linha, numa ordem fixa/alfabetica pro nome nao
    variar de roteiro pra roteiro -- resposta do Diogo: "Somar junto, ordem
    fixa").

    So entram lanches com EXATAMENTE 2 recheios -- com 1 ou com 3+ recheios
    ficam de fora do Casadinho, mas continuam normalmente no roteiro de
    cozinha normal (resposta do Diogo: "Só entra quem tem exatamente 2
    recheios (par)").

    Devolve lista de dicts {item, quantidade}, do maior pro menor volume."""
    combinados = {}  # chave normalizada (frozenset de 2 recheios) -> {"item": str, "quantidade": int}
    for texto, quantidade in cozinha_agregado.items():
        originais = _recheios_originais_do_lanche(texto)
        if len(originais) != 2:
            continue
        normalizados = [rotulo_service._normalizar_recheio(r) for r in originais]
        if not all(normalizados) or normalizados[0] == normalizados[1]:
            continue  # recheio vazio ou repetido (ex: "com Mussarela e Mussarela") nao e par de verdade
        pares = sorted(zip(normalizados, originais), key=lambda par: par[0])
        chave = frozenset(normalizados)
        item_texto = " e ".join(original.strip().title() for _norm, original in pares)
        if chave not in combinados:
            combinados[chave] = {"item": item_texto, "quantidade": 0}
        combinados[chave]["quantidade"] += quantidade

    return sorted(combinados.values(), key=lambda i: (-i["quantidade"], i["item"]))


def intervalo_do_dia(data_str: str):
    """Recebe DD/MM/AAAA e retorna (inicio, fim) como data pura (AAAA-MM-DD,
    sem hora/fuso) cobrindo o dia inteiro. O filtro entregaData do Maxiprod
    e do tipo LocalDate (corrigido em 08/10/2026 -- antes disso essas
    strings tinham hora e 'Z' porque a gente assumia que o campo era
    DateTime; o Maxiprod passou a rejeitar isso com erro 400 'variable
    inicio/fim is not compatible with the type of the current location')."""
    dia = datetime.strptime(data_str, "%d/%m/%Y")
    inicio = dia.strftime("%Y-%m-%d")
    fim = (dia + timedelta(days=1)).strftime("%Y-%m-%d")
    return inicio, fim


def intervalo_do_periodo(data_inicio_str: str, data_fim_str: str = None):
    """Recebe DD/MM/AAAA (inicio) e DD/MM/AAAA (fim, opcional -- se nao vier,
    usa o mesmo dia do inicio) e retorna (inicio, fim) como data pura
    (AAAA-MM-DD) cobrindo do inicio do dia de `data_inicio_str` ate o INICIO
    do dia seguinte a `data_fim_str` (ou seja, o periodo inclui o dia final
    inteiro). Ex: intervalo_do_periodo("09/09/2026", "10/09/2026") cobre
    09/09 e 10/09 inteiros. Ver nota sobre LocalDate em intervalo_do_dia."""
    data_fim_str = data_fim_str or data_inicio_str
    dia_inicio = datetime.strptime(data_inicio_str, "%d/%m/%Y")
    dia_fim = datetime.strptime(data_fim_str, "%d/%m/%Y")
    if dia_fim < dia_inicio:
        raise ValueError("Data fim nao pode ser anterior a data inicio.")
    inicio = dia_inicio.strftime("%Y-%m-%d")
    fim = (dia_fim + timedelta(days=1)).strftime("%Y-%m-%d")
    return inicio, fim


def _remover_primeiro_prefixo(texto: str, prefixos: tuple) -> str:
    """Tenta cada prefixo em ordem (plural antes de singular) e remove o
    primeiro que bater, sem deixar sobra de letra (ex: o "s" do plural)."""
    upper = texto.upper()
    for prefixo in prefixos:
        if upper.startswith(prefixo):
            return texto[len(prefixo):].strip()
    return texto


def classificar_item(descricao: str):
    """Retorna (tipo, texto_limpo) onde tipo e 'kit', 'mont' ou 'outro'."""
    descricao = (descricao or "").strip()
    upper = descricao.upper()
    if upper.startswith(PREFIXOS_KIT):
        return "kit", _remover_primeiro_prefixo(descricao, PREFIXOS_KIT)
    if upper.startswith(PREFIXOS_MONT):
        return "mont", _remover_primeiro_prefixo(descricao, PREFIXOS_MONT)
    return "outro", descricao


def _fallback_texto_sem_lanche(texto_limpo: str) -> bool:
    return bool(PADRAO_KIT_SEM_LANCHE.search(texto_limpo or ""))


def nome_cliente(pedido_bruto: dict) -> str:
    cliente_obj = pedido_bruto.get("cliente") or {}
    return cliente_obj.get("nomeFantasia") or cliente_obj.get("razaoSocial") or "(sem nome)"


def filtrar_pedidos_aprovados(pedidos_brutos: list):
    """Mantem so os pedidos com estado APROVADO -- ignora CANCELADO,
    DIGITACAO (rascunho) e AAPROVAR (aguardando aprovacao). Pedidos ja
    FATURADO/FATURADO_ENTREGA_FUTURA tambem ficam de fora por enquanto (se
    isso nao for o esperado -- ex: quiser que pedido ja faturado continue
    entrando no roteiro -- e so avisar que ajusto).

    Devolve (pedidos_aprovados, pedidos_ignorados), onde pedidos_ignorados e
    uma lista de dicts {numero, cliente, estado} pra conferencia."""
    aprovados = []
    ignorados = []
    for pedido in pedidos_brutos:
        if pedido.get("estado") == ESTADO_APROVADO:
            aprovados.append(pedido)
        else:
            ignorados.append({
                "numero": pedido.get("numero") or pedido.get("id"),
                "cliente": nome_cliente(pedido),
                "estado": pedido.get("estado"),
            })
    return aprovados, ignorados


CODIGO_PREFIXO_SECO = "COM"  # complemento seco (picking "Secos")
CODIGO_PREFIXO_SUCO = "BEB"  # bebida (picking "Sucos")
CODIGO_PREFIXO_FRUTA = "FRU"  # fruta (picking "Frutas") -- existia na composicao
# desde o inicio (ver comentario no topo do arquivo), mas so foi ligada no
# picking em 09/09/2026 (o Diogo reparou que frutas nao apareciam em lugar
# nenhum -- so secos/sucos tinham sido conectados na rodada anterior).


def _filhos_por_prefixo(filhos: list, prefixo: str):
    """Filtra os filhos (ver MaxiprodClient.buscar_estrutura_produtos) pelos
    que tem codigo comecando com o prefixo dado (MONT/COM/BEB/...)."""
    return [f for f in filhos if (f.get("codigo") or "").upper().startswith(prefixo)]


def _lanches_da_composicao(filhos: list):
    """Filtra os filhos pelos que tem codigo comecando com MONT -- esses sao
    os lanches de verdade."""
    return _filhos_por_prefixo(filhos, CODIGO_PREFIXO_LANCHE)


def _registrar_composicao(filhos: list, quantidade, cozinha_agregado, secos_agregado, sucos_agregado, frutas_agregado):
    """Soma lanches/secos/sucos/frutas de UMA composicao real (filhos do
    BOM) nos agregados do roteiro, multiplicando pela quantidade do pedido.
    Devolve sem_lanche (True se a composicao nao tiver nenhum MONT -- kit so
    de bebida/complemento). Compartilhado entre itens "kit" (nome comeca com
    KIT) e itens "outro" que, apesar do nome nao ter prefixo KIT/MONT, tem
    uma composicao real cadastrada mesmo assim (ver comentario em
    processar_pedidos sobre o pedido 4208/ACM, 11/09/2026)."""
    lanches = _lanches_da_composicao(filhos)
    sem_lanche = len(lanches) == 0
    for lanche in lanches:
        qtd_lanche = quantidade * (lanche.get("quantidade_liquida") or 1)
        cozinha_agregado[lanche["descricao"]] += round(qtd_lanche)
    for seco in _filhos_por_prefixo(filhos, CODIGO_PREFIXO_SECO):
        qtd_seco = quantidade * (seco.get("quantidade_liquida") or 1)
        secos_agregado[seco["descricao"]] += round(qtd_seco)
    for suco in _filhos_por_prefixo(filhos, CODIGO_PREFIXO_SUCO):
        qtd_suco = quantidade * (suco.get("quantidade_liquida") or 1)
        sucos_agregado[suco["descricao"]] += round(qtd_suco)
    for fruta in _filhos_por_prefixo(filhos, CODIGO_PREFIXO_FRUTA):
        qtd_fruta = quantidade * (fruta.get("quantidade_liquida") or 1)
        frutas_agregado[fruta["descricao"]] += round(qtd_fruta)
    return sem_lanche


def _registrar_item_avulso_por_codigo_proprio(codigo_proprio, texto_limpo, quantidade,
                                               cozinha_agregado, secos_agregado, sucos_agregado, frutas_agregado):
    """Um item 'outro' (descricao sem prefixo KIT/MONT, ex: nome comercial
    customizado) que nao tem nenhum MONT na composicao dos filhos (ou nem
    tem filhos -- produto atomico, nao kit) pode mesmo assim SER, ele
    proprio, um MONT/FRU/BEB/COM de verdade -- caso do pedido 5333
    (Federacao Paulista de Futebol, 11/09/2026): "Baguete Simples com
    Presunto e Mussarela" (codigo_proprio MONT03810) e "Banana" (codigo_
    proprio FRU002) vendidos avulsos com nome comercial em vez do texto
    padrao. Soma direto no agregado certo usando o proprio texto da
    descricao (igual um item 'mont' avulso comum) -- sem passar pela tabela
    de Montagem, ja que nao e kit e nao tem o que montar.

    Devolve True se o codigo_proprio bateu com algum prefixo conhecido (e
    portanto o item foi contado em algum lugar); False se nao bateu com
    nada (deve continuar em 'outros itens')."""
    codigo_upper = (codigo_proprio or "").upper()
    if codigo_upper.startswith(CODIGO_PREFIXO_LANCHE):
        cozinha_agregado[texto_limpo] += quantidade
        return True
    if codigo_upper.startswith(CODIGO_PREFIXO_FRUTA):
        frutas_agregado[texto_limpo] += quantidade
        return True
    if codigo_upper.startswith(CODIGO_PREFIXO_SUCO):
        sucos_agregado[texto_limpo] += quantidade
        return True
    if codigo_upper.startswith(CODIGO_PREFIXO_SECO):
        secos_agregado[texto_limpo] += quantidade
        return True
    return False


def processar_pedidos(pedidos_brutos: list, client: MaxiprodClient = None):
    """
    Processa a lista de pedidos brutos vinda da API e devolve:

    cozinha_agregado: dict {texto_lanche: quantidade_total} -- pronto pra
        virar as colunas A:C da aba "Lançamento" (Nº / Item / Quantidade).
    montagem_kits: lista de dicts {numero, cliente, entrega_data, kit,
        quantidade, sem_lanche, revisar} -- um por (pedido, tipo de kit).
        sem_lanche=True pra kits sem nenhum lanche de verdade (so bebida/
        complemento). revisar=True quando nao foi possivel confirmar a
        composicao real (caiu no fallback por texto).
    montagem_outros: lista de dicts {numero, cliente, item, quantidade} --
        itens que nao sao kit nem lanche avulso (embalagem, combo, etc.).
    pedidos_sem_producao: lista de numeros de pedido que nao tinham nenhum
        item KIT nem MONT (nada pra cozinha/montagem, so outros itens).
    secos_agregado: dict {descricao: quantidade_total} -- complementos secos
        (codigo COM...) que vieram de dentro da composicao real dos KITs,
        pra picking. So cobre kits com composicao confirmada (revisar=False
        -- nos "revisar" nao da pra saber os secos/sucos de dentro, so o
        fallback pelo nome do kit).
    sucos_agregado: dict {descricao: quantidade_total} -- bebidas (codigo
        BEB...) de dentro dos KITs, mesma logica/limitacao dos secos.
    frutas_agregado: dict {descricao: quantidade_total} -- frutas (codigo
        FRU...) de dentro dos KITs, mesma logica/limitacao dos secos/sucos.
    """
    client = client or MaxiprodClient()
    cozinha_agregado = defaultdict(int)
    montagem_kits = []
    montagem_outros = []
    pedidos_sem_producao = []
    secos_agregado = defaultdict(int)
    sucos_agregado = defaultdict(int)
    frutas_agregado = defaultdict(int)

    # --- Passo 1: classifica cada item e coleta os itemId dos KITs pra
    # buscar a composicao de todos de uma vez so (evita 1 chamada por linha
    # de pedido -- o mesmo kit se repete em varios pedidos/dias). ---
    pedidos_itens_classificados = []  # (numero, cliente, entrega_data, [ (tipo, texto_limpo, item_id, quantidade), ... ])
    ids_para_buscar = set()

    for pedido_bruto in pedidos_brutos:
        numero = pedido_bruto.get("numero") or pedido_bruto.get("id")
        cliente = nome_cliente(pedido_bruto)
        entrega_data = pedido_bruto.get("entregaData")
        itens = pedido_bruto.get("itensDoPedidoDeVenda") or []

        itens_classificados = []
        for item in itens:
            descricao = item.get("descricao") or ""
            quantidade = item.get("quantidade") or 0
            item_id = item.get("itemId")
            if not quantidade:
                continue
            tipo, texto_limpo = classificar_item(descricao)
            itens_classificados.append((tipo, texto_limpo, item_id, quantidade))
            if tipo in ("kit", "outro") and item_id is not None:
                # "outro" tambem entra aqui: descoberto em 11/09/2026 (pedido
                # 4208, ACM) que existem itens de pedidos institucionais/
                # doacao com nome customizado (ex: "Baguete com Presunto e
                # Queijo, Suco Natural One 180 ml e Moranguete") que NAO
                # comecam com "KIT" mas tem uma composicao real cadastrada
                # igualzinha a de um kit (MONT+BEB+COM). Sem isso, esses
                # pedidos sumiam do roteiro (caiam em "outros itens" sem
                # nunca ter a composicao consultada). Ver investigar_pedido_
                # detalhe.py / investigar_composicao_kit.py --id.
                ids_para_buscar.add(item_id)

        pedidos_itens_classificados.append((numero, cliente, entrega_data, itens_classificados))

    # --- Passo 2: busca a composicao real de todos os kits encontrados, de
    # uma vez so. ---
    composicoes = {}
    if ids_para_buscar:
        try:
            composicoes = client.buscar_estrutura_produtos(list(ids_para_buscar))
        except Exception as e:  # nao deixa a falta de composicao travar o roteiro inteiro
            print(f"  Aviso: falha ao buscar composicao dos kits ({e}). Usando texto da descricao como fallback pra todos os kits.")
            composicoes = {}

    # Codigo PROPRIO de cada item (nao dos filhos) -- so usado pro item
    # "outro" que nao tiver MONT na composicao dos filhos (ver pedido 5333,
    # comentario no topo do arquivo e em _registrar_item_avulso_por_codigo_
    # proprio). Buscar pra todos os ids ja levantados nao tem custo extra
    # relevante (mesma lista pequena de ids unicos do periodo).
    itens_cadastro = {}
    if ids_para_buscar:
        try:
            itens_cadastro = client.buscar_itens_por_id(list(ids_para_buscar))
        except Exception as e:
            print(f"  Aviso: falha ao buscar codigo proprio dos itens ({e}). Itens avulsos com nome customizado podem cair em 'outros itens'.")
            itens_cadastro = {}

    # --- Passo 3: monta os roteiros usando a composicao real quando
    # disponivel, com fallback por texto quando nao. ---
    for numero, cliente, entrega_data, itens_classificados in pedidos_itens_classificados:
        teve_producao = False
        for tipo, texto_limpo, item_id, quantidade in itens_classificados:
            if tipo == "kit":
                teve_producao = True
                filhos = composicoes.get(item_id) if item_id is not None else None
                # Codigo PROPRIO do kit (ex: "KIT0113") -- pedido do Diogo em
                # 13/09/2026 pra mostrar junto do nome na tela de Montagem
                # (ajuda a diferenciar kits com nome igual/generico mas
                # cadastros diferentes, ex: KIT0001 x KIT0219 "Personalizado").
                cadastro = itens_cadastro.get(item_id) if item_id is not None else None
                codigo_kit = (cadastro or {}).get("codigo") or None

                if filhos is not None:
                    sem_lanche = _registrar_composicao(
                        filhos, quantidade, cozinha_agregado, secos_agregado, sucos_agregado, frutas_agregado
                    )
                    montagem_kits.append({
                        "numero": numero, "cliente": cliente, "entrega_data": entrega_data,
                        "kit": texto_limpo, "codigo_kit": codigo_kit, "quantidade": quantidade,
                        "sem_lanche": sem_lanche, "revisar": False,
                    })
                else:
                    # Fallback: nao foi possivel confirmar a composicao real
                    # (sem itemId, produto sem estrutura, ou falha na busca).
                    sem_lanche = _fallback_texto_sem_lanche(texto_limpo)
                    if not sem_lanche:
                        cozinha_agregado[texto_limpo] += quantidade
                    montagem_kits.append({
                        "numero": numero, "cliente": cliente, "entrega_data": entrega_data,
                        "kit": texto_limpo, "codigo_kit": codigo_kit, "quantidade": quantidade,
                        "sem_lanche": sem_lanche, "revisar": True,
                    })

            elif tipo == "mont":
                teve_producao = True
                cozinha_agregado[texto_limpo] += quantidade
            else:
                # "outro" (nao comeca com KIT/MONT) -- mas se tiver itemId E
                # uma composicao real cadastrada COM PELO MENOS UM LANCHE
                # (MONT) de verdade (ver comentario no Passo 1), trata igual a
                # um kit de verdade em vez de jogar pra "outros itens".
                #
                # Se a composicao existir mas nao tiver NENHUM MONT (so
                # embalagem/complemento, tipo "Combo FlowPack Kraft" e "Combo
                # Caixinha Kraft Personalizada" -- confirmado em 11/09/2026
                # que ficam MISTURADOS com os kits de verdade na tela de
                # Montagem se a gente promover todo mundo que tem QUALQUER
                # composicao) continua indo pra "outros itens" exatamente
                # como antes -- combos/embalagem de um lado, kits/lanches do
                # outro, igual sempre foi.
                filhos = composicoes.get(item_id) if item_id is not None else None
                lanches = _lanches_da_composicao(filhos) if filhos is not None else []
                cadastro = itens_cadastro.get(item_id) if item_id is not None else None
                if lanches:
                    teve_producao = True
                    sem_lanche = _registrar_composicao(
                        filhos, quantidade, cozinha_agregado, secos_agregado, sucos_agregado, frutas_agregado
                    )
                    montagem_kits.append({
                        "numero": numero, "cliente": cliente, "entrega_data": entrega_data,
                        "kit": texto_limpo, "codigo_kit": (cadastro or {}).get("codigo") or None,
                        "quantidade": quantidade,
                        "sem_lanche": sem_lanche, "revisar": False,
                    })
                else:
                    # Sem MONT na composicao dos filhos (ou sem filhos
                    # nenhum) -- mas o item pode SER, ele proprio, um MONT/
                    # FRU/BEB/COM de verdade vendido avulso com nome
                    # comercial (ver pedido 5333, comentario no topo do
                    # arquivo). Confere o codigo PROPRIO do item antes de
                    # desistir e jogar pra "outros itens".
                    codigo_proprio = (cadastro or {}).get("codigo")
                    reconhecido = _registrar_item_avulso_por_codigo_proprio(
                        codigo_proprio, texto_limpo, quantidade,
                        cozinha_agregado, secos_agregado, sucos_agregado, frutas_agregado,
                    )
                    if reconhecido:
                        teve_producao = True
                    else:
                        montagem_outros.append({
                            "numero": numero, "cliente": cliente,
                            "item": texto_limpo, "quantidade": quantidade,
                        })

        if not teve_producao:
            pedidos_sem_producao.append(numero)

    return cozinha_agregado, montagem_kits, montagem_outros, pedidos_sem_producao, secos_agregado, sucos_agregado, frutas_agregado


def buscar_e_processar(data_inicio_str: str, data_fim_str: str = None):
    """Busca no Maxiprod os pedidos com entrega entre `data_inicio_str` e
    `data_fim_str` (ambos DD/MM/AAAA, inclusive dos dois lados; se
    `data_fim_str` vier vazio/None, busca so o dia de `data_inicio_str`) e ja
    devolve tudo processado (ver processar_pedidos)."""
    client = MaxiprodClient()
    inicio_iso, fim_iso = intervalo_do_periodo(data_inicio_str, data_fim_str)
    pedidos_brutos, total_pedidos_no_periodo = client.buscar_todos_pedidos_por_data_entrega(inicio_iso, fim_iso)
    pedidos_aprovados, pedidos_ignorados_estado = filtrar_pedidos_aprovados(pedidos_brutos)
    (cozinha_agregado, montagem_kits, montagem_outros, pedidos_sem_producao,
     secos_agregado, sucos_agregado, frutas_agregado) = processar_pedidos(pedidos_aprovados, client)
    return {
        "total_pedidos": len(pedidos_aprovados),
        "total_pedidos_no_periodo": total_pedidos_no_periodo,
        "pedidos_ignorados_estado": pedidos_ignorados_estado,
        "cozinha_agregado": cozinha_agregado,
        "montagem_kits": montagem_kits,
        "montagem_outros": montagem_outros,
        "pedidos_sem_producao": pedidos_sem_producao,
        "secos_agregado": secos_agregado,
        "sucos_agregado": sucos_agregado,
        "frutas_agregado": frutas_agregado,
    }
