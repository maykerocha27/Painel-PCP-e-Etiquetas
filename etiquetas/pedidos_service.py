"""
Logica compartilhada entre o main.py (linha de comando) e o dashboard.py
(interface web): busca pedidos no Maxiprod por data de entrega e gera as
etiquetas (um arquivo PDF por caixa).
"""
from datetime import datetime, timedelta

from . import config
from .maxiprod_client import MaxiprodClient
from .label_generator import gerar_etiquetas_pedido


# Quantos kits cabem em cada caixa, por TIPO DE EMBALAGEM. Descoberto em
# 11/09 (pedido 4208): o numero de kits por caixa NAO e sempre o mesmo --
# depende do tipo fisico de embalagem usado no pedido, que aparece na
# descricao de um dos itens (ex: "Combo FlowPack Kraft", "Combo Caixinha
# Kraft Personalizada"). A chave e procurada dentro da descricao do item
# (case-insensitive, sem acento ja nao e um problema pq comparamos so letras
# maiusculas simples aqui). Se aparecer um tipo de embalagem novo que nao
# esta nessa lista, cai no padrao de KITS_POR_CAIXA do .env E gera um aviso
# (pra nao ficar errado silenciosamente).
EMBALAGENS_KITS_POR_CAIXA = {
    "FLOWPACK": 25,
    "CAIXINHA": 24,
    "SACO KRAFT": 25,
    "BERCO GG": 15,
    "BERCO SNACK": 15,
}

# Excecao manual de kits/caixa por NUMERO DE PEDIDO especifico. Tem
# prioridade sobre EMBALAGENS_KITS_POR_CAIXA -- usado quando um pedido
# pontual precisa de uma caixa maior/menor que o padrao da embalagem
# detectada automaticamente (ex: pedido grande que o cliente quer agrupar
# em menos volumes pra facilitar o transporte). Adicionar/remover linhas
# aqui conforme pedido do Mayke.
PEDIDOS_KITS_POR_CAIXA_OVERRIDE = {
    "6183": 80,  # Ar Agencia Executiva de Eventos e Projetos Especiais LTDA -- pedido 13/10, pra dar 30 volumes
    "6381": 25,  # amsports -- pedido 14/10, e Combo FlowPack (25/caixa) mas a deteccao automatica
                 # errou e usou Caixinha (24/caixa); so esse pedido teve esse problema, os outros
                 # FlowPack continuam detectando certo sozinhos.
    "6323": 72,  # pedido do Mayke, 15/10 -- 72 kits por caixa
}

# Excecao manual mais forte: substitui os GRUPOS INTEIROS de um pedido (nome +
# quantidade + kits_por_caixa de cada um), ignorando a deteccao automatica de
# itens/embalagem por completo. Usado quando um pedido tem produtos bem
# diferentes entre si, cada um com seu proprio tamanho de caixa (ex: pedido
# 6379, 13/10: biscoito numa caixa de 500, suco em caixas de 54, bolinho em
# caixas de 225 -- confirmado pelo Mayke, bate com "14 caixas no total").
# Tem prioridade sobre EMBALAGENS_KITS_POR_CAIXA e sobre
# PEDIDOS_KITS_POR_CAIXA_OVERRIDE (se o pedido estiver aqui, os dois acima
# sao ignorados pra esse pedido).
PEDIDOS_GRUPOS_OVERRIDE = {
    "6379": [
        {"nome": "Club Social", "quantidade": 500, "kits_por_caixa": 500},   # 1 CX de 500
        {"nome": "Sucos", "quantidade": 490, "kits_por_caixa": 54},          # 9 CX de 54 + 1 CX de 4
        {"nome": "Bolinho", "quantidade": 500, "kits_por_caixa": 225},       # 2 CX de 225 + 1 CX de 50
    ],  # total: 1 + 10 + 3 = 14 caixas
}

# Itens "extras" que aparecem no pedido mas NAO sao um modelo de kit (ex:
# "Adesivo Personalizado"). Descoberto em 21/09 (pedido 5440): esse tipo de
# item estava sendo tratado como se fosse mais um modelo de kit, virando
# grupo/caixa proprio.
#
# Comportamento CONFIRMADO em producao no pedido 5911 (23/09): o item e
# EXCLUIDO POR COMPLETO -- nao vira grupo, nao conta na quantidade, NAO gera
# caixa/etiqueta propria. (Tinha uma versao intermediaria, em 21/09, que
# deixava ele virar grupo normal -- so nao contava na soma -- mas isso
# dobrou o numero de caixas do pedido 5911, que tinha 200 kits reais + 200
# de adesivo: virou 16 caixas [8 do kit + 8 do adesivo] quando o certo era
# 8. Confirmado pelo Mayke: "o certo nessa ordem seria 8 volumes nao 16".
# Voltou pra exclusao completa por causa disso.)
#
# A palavra-chave e procurada na descricao do item (mesmo jeito que
# EMBALAGENS_KITS_POR_CAIXA, sem acento e case-insensitive). Se aparecer
# outro tipo de item "extra" parecido no futuro (brinde, amostra, etc.), e
# so adicionar a palavra-chave aqui.
ITENS_IGNORADOS_NA_CONTAGEM = [
    "ADESIVO",
]


def _sem_acentos(texto: str) -> str:
    """Remove acentos comuns em PT-BR pra comparacao de texto ficar mais
    tolerante (ex: 'BERÇO' -> 'BERCO')."""
    substituicoes = str.maketrans(
        "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇáàâãäéèêëíìîïóòôõöúùûüç",
        "AAAAAEEEEIIIIOOOOOUUUUCaaaaaeeeeiiiiooooouuuuc",
    )
    return texto.translate(substituicoes)


def _analisar_itens(pedido_bruto: dict):
    """Analisa os itens do pedido e separa: (1) qual item e a EMBALAGEM
    (define quantos kits cabem por caixa) e (2) os GRUPOS DE KIT (um por
    modelo/sabor de kit, cada um com sua propria quantidade).

    Descoberto em 11/09 (pedidos 4208 e 5652): um pedido pode ter VARIOS
    modelos de kit diferentes na mesma nota (ex: pedido 5652 tinha "Kit Bom
    Gosto - Uva" 30un, "Kit Pra Ja - Laranja" 30un, "Kit Essencial do dia -
    Laranja" 25un e "KIT Suco Laranja - Custo Beneficio..." 5un, todos no
    MESMO pedido). Cada modelo tem que virar caixas SEPARADAS -- nunca
    misturar kits de modelos diferentes na mesma caixa -- mas a numeracao de
    caixa (ex: 01/06) continua em sequencia unica pro pedido inteiro.

    Confirmado batendo com `volumesQuantidade` (campo que o proprio Maxiprod
    calcula): pro pedido 5652, dividindo cada modelo separadamente por 25
    (30->2 caixas, 30->2, 25->1, 5->1) da exatamente 6 caixas, que e o
    volumesQuantidade real desse pedido -- ou seja, o Maxiprod ja calcula
    caixa por modelo tambem (so que sempre assumindo 25/caixa, sem saber das
    embalagens Caixinha=24 / Berco=15 etc que a gente usa).

    O item de EMBALAGEM (ex: "Combo FlowPack Kraft") e reconhecido pela
    tabela EMBALAGENS_KITS_POR_CAIXA e EXCLUIDO dos grupos de kit (ele nao e
    um modelo de kit, e a caixa/embalagem em si). Todo item que sobra vira
    um grupo de kit.

    Retorna (grupos, kits_por_caixa, aviso):
      - grupos: lista de {"nome": descricao_do_item, "quantidade": int}.
        Itens cuja descricao bate com ITENS_IGNORADOS_NA_CONTAGEM (ex:
        adesivo) NAO entram aqui -- sao excluidos por completo (nao viram
        grupo, nao contam, nao geram caixa/etiqueta propria).
      - kits_por_caixa: int
      - aviso: None se reconheceu a embalagem, ou uma mensagem se nao
    """
    itens = pedido_bruto.get("itensDoPedidoDeVenda") or []

    indice_embalagem = None
    kits_por_caixa = config.KITS_POR_CAIXA
    aviso = None

    # 1a tentativa: reconhece o tipo de embalagem por palavra-chave conhecida.
    for i, item in enumerate(itens):
        descricao = _sem_acentos((item.get("descricao") or "")).upper()
        for chave, capacidade in EMBALAGENS_KITS_POR_CAIXA.items():
            if chave in descricao:
                indice_embalagem = i
                kits_por_caixa = capacidade
                break
        if indice_embalagem is not None:
            break

    if indice_embalagem is None:
        # 2a tentativa: nao reconhecemos o tipo, mas o item de embalagem
        # costuma comecar com "Combo" -- assume esse como embalagem (pra nao
        # contar ele como se fosse mais um modelo de kit) e avisa pra
        # confirmar o tamanho certo da caixa.
        for i, item in enumerate(itens):
            descricao = _sem_acentos((item.get("descricao") or "")).strip().upper()
            if descricao.startswith("COMBO"):
                indice_embalagem = i
                nome_original = (item.get("descricao") or "").strip()
                aviso = (
                    f"embalagem \"{nome_original}\" nao reconhecida -- usando o padrao de "
                    f"{config.KITS_POR_CAIXA} kits/caixa do .env. CONFIRME o tamanho certo "
                    f"da caixa antes de imprimir/enviar."
                )
                break

    if indice_embalagem is None and itens:
        aviso = (
            "nao foi possivel identificar qual item e a embalagem do pedido -- "
            f"usando o padrao de {config.KITS_POR_CAIXA} kits/caixa do .env pra TODOS "
            "os itens. CONFIRME manualmente antes de imprimir/enviar."
        )

    grupos = []
    for i, item in enumerate(itens):
        if i == indice_embalagem:
            continue
        nome = (item.get("descricao") or "").strip()
        descricao_norm = _sem_acentos(nome).upper()
        if any(chave in descricao_norm for chave in ITENS_IGNORADOS_NA_CONTAGEM):
            continue
        quantidade = item.get("quantidade") or 0
        if quantidade <= 0:
            continue
        grupos.append({"nome": nome, "quantidade": quantidade})

    return grupos, kits_por_caixa, aviso


def adaptar_pedido(pedido_bruto: dict) -> dict:
    """Converte o formato retornado pela API do Maxiprod pro formato que o
    label_generator.py espera."""
    cliente_obj = pedido_bruto.get("cliente") or {}
    nome_cliente = cliente_obj.get("nomeFantasia") or cliente_obj.get("razaoSocial") or ""

    entrega_data = pedido_bruto.get("entregaData")
    data_formatada = None
    if entrega_data:
        # entregaData vem em ISO 8601 (ex: "2026-08-25T00:00:00"); reformata pra DD/MM/AAAA.
        try:
            data_formatada = datetime.fromisoformat(entrega_data.replace("Z", "")).strftime("%d/%m/%Y")
        except ValueError:
            data_formatada = entrega_data

    pedido_id_bruto = str(pedido_bruto.get("numero") or pedido_bruto.get("id") or "")

    override_grupos = PEDIDOS_GRUPOS_OVERRIDE.get(pedido_id_bruto)
    if override_grupos:
        # Excecao manual mais forte: ignora a deteccao automatica de
        # itens/embalagem por completo e usa os grupos (com seu proprio
        # kits_por_caixa cada) definidos em PEDIDOS_GRUPOS_OVERRIDE.
        grupos_kits = override_grupos
        kits_por_caixa = config.KITS_POR_CAIXA  # nao usado de fato (cada grupo tem o seu), so pra manter o campo preenchido
        aviso_embalagem = None
    else:
        grupos_kits, kits_por_caixa, aviso_embalagem = _analisar_itens(pedido_bruto)
        override_kits_por_caixa = PEDIDOS_KITS_POR_CAIXA_OVERRIDE.get(pedido_id_bruto)
        if override_kits_por_caixa:
            kits_por_caixa = override_kits_por_caixa
            aviso_embalagem = None  # excecao manual confirmada -- nao precisa mais do aviso de embalagem nao reconhecida

    quantidade_total = sum(g["quantidade"] for g in grupos_kits)

    return {
        "id": pedido_bruto.get("numero") or pedido_bruto.get("id"),
        "cliente": nome_cliente,
        "data": data_formatada,
        "quantidadeKits": quantidade_total,
        "kits_por_caixa": kits_por_caixa,
        "aviso_embalagem": aviso_embalagem,
        "grupos_kits": grupos_kits,
    }


def intervalo_do_dia(data_str: str):
    """Recebe DD/MM/AAAA e retorna (inicio, fim) como datas simples AAAA-MM-DD
    (sem horario/timezone) cobrindo o dia inteiro.

    ATUALIZADO em 08/10: o Maxiprod mudou o tipo esperado pelo filtro de
    entregaData de DateTime pra LocalDate (mesmo problema encontrado e
    corrigido no projeto "Roteiro PCP") -- mandar a data com
    "T00:00:00Z" (formato DateTime) agora da erro 400. Trocado pra
    data pura (so AAAA-MM-DD), que e o que o scalar LocalDate espera.
    """
    dia = datetime.strptime(data_str, "%d/%m/%Y")
    inicio = dia.strftime("%Y-%m-%d")
    fim = (dia + timedelta(days=1)).strftime("%Y-%m-%d")
    return inicio, fim


def buscar_e_gerar_etiquetas(data_str: str, diretorio=None):
    """
    Busca no Maxiprod os pedidos com entrega em `data_str` (DD/MM/AAAA) e gera
    as etiquetas (um arquivo PDF por caixa) pra cada um.

    Retorna uma lista de dicts, um por etiqueta gerada (ver label_generator.py
    -> gerar_etiquetas_pedido pro formato de cada item), e o total de pedidos
    encontrados na API (antes de filtrar os sem quantidade de kits).
    """
    client = MaxiprodClient()
    inicio_iso, fim_iso = intervalo_do_dia(data_str)

    resultado = client.buscar_pedidos_por_data_entrega(inicio_iso, fim_iso)
    pedidos_brutos = resultado.get("items", [])
    total_pedidos = resultado.get("totalCount", len(pedidos_brutos))

    todas_etiquetas = []
    pedidos_pulados = []
    avisos = []
    for pedido_bruto in pedidos_brutos:
        pedido = adaptar_pedido(pedido_bruto)
        if not pedido["quantidadeKits"]:
            pedidos_pulados.append(pedido["id"])
            continue
        if pedido["aviso_embalagem"]:
            avisos.append(f"Pedido {pedido['id']}: {pedido['aviso_embalagem']}")
        etiquetas = gerar_etiquetas_pedido(pedido, diretorio=diretorio)
        todas_etiquetas.extend(etiquetas)

    return {
        "etiquetas": todas_etiquetas,
        "total_pedidos": total_pedidos,
        "pedidos_pulados": pedidos_pulados,
        "avisos": avisos,
    }
