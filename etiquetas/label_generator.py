"""
Gera a etiqueta de identificacao de caixa, no formato:

    DATA:
    23/08/2026

    ID:
    5070

    CLIENTE:
    Nome do Cliente

    KITS NA CAIXA:              CAIXA:
    25                          04/05

Cada pedido pode gerar varias caixas (KITS_POR_CAIXA definido no .env, padrao 25).
Ex: pedido com 105 kits -> 5 caixas (25,25,25,25,5), numeradas 01/05..05/05.

Cada PEDIDO (cliente) vira UM UNICO ARQUIVO PDF, com uma pagina por caixa —
assim da pra imprimir todas as etiquetas de um cliente de uma vez so (um
unico trabalho de impressao) em vez de mandar um arquivo separado pra cada
caixa.

Formato PDF foi escolhido por ser compativel com qualquer impressora instalada
via driver do Windows (inclusive impressoras de transferencia termica com
ribbon, como a 4BARCODE 4B-2054TG) sem depender de comandos especificos do
fabricante (ZPL/EPL).
"""
import math
import re
from datetime import date
from pathlib import Path
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from . import config


def _dividir_em_caixas(quantidade_total: int, kits_por_caixa: int):
    """Retorna uma lista com a quantidade de kits em cada caixa."""
    if quantidade_total <= 0:
        return []
    num_caixas = math.ceil(quantidade_total / kits_por_caixa)
    caixas = []
    restante = quantidade_total
    for _ in range(num_caixas):
        qtd = min(kits_por_caixa, restante)
        caixas.append(qtd)
        restante -= qtd
    return caixas


def _desenhar_campo(c, x, y, rotulo, valor, largura_disponivel, fonte_rotulo=11, fonte_valor=30, fonte_valor_min=10):
    """Desenha um campo no estilo 'ROTULO:' pequeno em cima e valor grande embaixo.
    Encolhe a fonte do valor automaticamente se o texto nao couber na largura
    disponivel. Retorna o novo y (topo do proximo campo)."""
    c.setFont("Helvetica", fonte_rotulo)
    c.drawString(x, y, rotulo)
    y -= (fonte_valor * 0.9)

    valor = str(valor)
    fonte = fonte_valor
    while fonte > fonte_valor_min and c.stringWidth(valor, "Helvetica-Bold", fonte) > largura_disponivel:
        fonte -= 1

    c.setFont("Helvetica-Bold", fonte)
    c.drawString(x, y, valor)
    y -= (fonte_valor * 0.35)
    return y


def _quebrar_linhas(c, texto, fonte_nome, tamanho_fonte, largura_disponivel):
    """Quebra o texto em linhas que cabem na largura disponivel (quebra por palavra)."""
    palavras = texto.split()
    linhas = []
    linha_atual = ""
    for palavra in palavras:
        candidata = f"{linha_atual} {palavra}".strip()
        if c.stringWidth(candidata, fonte_nome, tamanho_fonte) <= largura_disponivel:
            linha_atual = candidata
        else:
            if linha_atual:
                linhas.append(linha_atual)
            linha_atual = palavra
    if linha_atual:
        linhas.append(linha_atual)
    return linhas


def _desenhar_campo_multilinha(c, x, y, rotulo, valor, largura_disponivel, fonte_rotulo=11,
                                fonte_valor=16, fonte_valor_min=9, max_linhas=2):
    """Como _desenhar_campo, mas quebra o valor em ate `max_linhas` linhas em vez de
    encolher a fonte indefinidamente. Se ainda assim nao couber, encolhe a fonte
    ate caber em max_linhas."""
    c.setFont("Helvetica", fonte_rotulo)
    c.drawString(x, y, rotulo)
    y -= (fonte_valor * 0.9)

    valor = str(valor)
    fonte = fonte_valor
    linhas = _quebrar_linhas(c, valor, "Helvetica-Bold", fonte, largura_disponivel)
    while len(linhas) > max_linhas and fonte > fonte_valor_min:
        fonte -= 1
        linhas = _quebrar_linhas(c, valor, "Helvetica-Bold", fonte, largura_disponivel)

    c.setFont("Helvetica-Bold", fonte)
    for linha in linhas[:max_linhas]:
        c.drawString(x, y, linha)
        y -= fonte * 1.15

    y -= (fonte_valor * 0.2)
    return y


def _slugify(texto: str) -> str:
    """Deixa um texto seguro pra usar em nome de arquivo."""
    texto = re.sub(r"[^\w\-]+", "_", str(texto), flags=re.UNICODE)
    return texto.strip("_") or "sem_id"


def _desenhar_etiqueta(c, largura, altura, pedido_id, cliente, data_str, kits_nesta_caixa, indice, total_caixas):
    """Desenha uma etiqueta (uma pagina) no canvas ja aberto.

    Layout pensado pra etiqueta DEITADA (ex: 105x70.5mm — mais larga que
    alta): DATA e ID lado a lado no topo, CLIENTE no meio (largura toda),
    KITS NA CAIXA embaixo a esquerda e o contador de caixa (ex: 04/05)
    embaixo a direita.
    """
    margem = 5 * mm
    gap_col = 5 * mm
    meio = largura / 2

    x_esq = margem
    x_dir = meio + gap_col / 2
    largura_col_esq = (meio - gap_col / 2) - margem
    largura_col_dir = (largura - margem) - x_dir

    y = altura - margem - 2 * mm

    # Linha 1: DATA (esquerda) / ID (direita). O ID fica com uma fonte maior
    # (destaque, a pedido do Mayke) -- por isso desenhamos ele primeiro pra
    # descobrir o y final mais baixo dos dois e usar esse como referencia
    # pra proxima linha (senao o ID, maior, invadiria a linha do CLIENTE).
    y_apos_data = _desenhar_campo(c, x_esq, y, "DATA:", data_str, largura_col_esq,
                                   fonte_rotulo=10, fonte_valor=28, fonte_valor_min=14)
    y_apos_id = _desenhar_campo(c, x_dir, y, "ID:", pedido_id, largura_col_dir,
                                 fonte_rotulo=10, fonte_valor=36, fonte_valor_min=18)
    y = min(y_apos_data, y_apos_id) - 3 * mm

    # Linha 2: CLIENTE (largura toda)
    if cliente:
        largura_total_disponivel = largura - 2 * margem
        y = _desenhar_campo_multilinha(c, x_esq, y, "CLIENTE:", cliente, largura_total_disponivel,
                                        fonte_rotulo=10, fonte_valor=16, fonte_valor_min=9, max_linhas=2)

    # Linha 3: KITS NA CAIXA (esquerda) e CAIXA (contador, ex: 01/03) na
    # direita, na MESMA linha horizontal (mesmo fonte_valor pra alinhar).
    # Fica ANCORADA perto da base da etiqueta (nao logo depois do CLIENTE),
    # pra preencher a etiqueta toda mesmo quando o nome do cliente e curto
    # (senao sobra um espaco em branco grande embaixo). So sobe (fica mais
    # perto do topo) se o CLIENTE ocupar tanto espaco a ponto de encostar.
    y_base_linha3 = margem + 18 * mm
    y_linha3 = min(y - 3 * mm, y_base_linha3)

    _desenhar_campo(c, x_esq, y_linha3, "KITS NA CAIXA:", kits_nesta_caixa, largura_col_esq,
                     fonte_rotulo=10, fonte_valor=30, fonte_valor_min=16)

    contador = f"{indice:02d}/{total_caixas:02d}"
    _desenhar_campo(c, x_dir, y_linha3, "CAIXA:", contador, largura_col_dir,
                     fonte_rotulo=10, fonte_valor=30, fonte_valor_min=16)


def gerar_etiquetas_pedido(pedido: dict, diretorio: Path = None) -> list:
    """
    pedido esperado (ver README/pedidos_service.py pro mapeamento real de campos):
    {
        "id": "5070",
        "cliente": "Nome do Cliente",
        "data": "23/08/2026",             # opcional; se ausente usa a data de hoje
        "kits_por_caixa": 25,             # opcional; cai no .env se ausente
        "grupos_kits": [                  # um item por MODELO de kit no pedido
            {"nome": "Kit Bom Gosto - Uva", "quantidade": 30},
            {"nome": "Kit Pra Ja - Laranja", "quantidade": 30},
        ],
        "quantidadeKits": 60,             # soma dos grupos (usado como fallback se "grupos_kits" ausente)
    }

    Gera UM UNICO ARQUIVO PDF por pedido/cliente, com uma pagina por caixa.
    Retorna uma lista de dicts, um por etiqueta (caixa) gerada -- todas as
    entradas de um mesmo pedido apontam pro MESMO arquivo ("caminho"), cada
    uma com sua "pagina" (indice 0-based) dentro desse arquivo:
        {"caminho": Path, "pedido_id": str, "cliente": str, "indice": int,
         "total_caixas": int, "kits": int, "label_id": str, "pagina": int}
    """
    pedido_id = str(pedido.get("id", "sem_id"))
    cliente = pedido.get("cliente", "")
    data_str = pedido.get("data") or date.today().strftime("%d/%m/%Y")
    # Kits por caixa pode variar por pedido (depende do tipo de embalagem --
    # ver EMBALAGENS_KITS_POR_CAIXA em pedidos_service.py). Se o pedido nao
    # trouxer esse valor (ex: chamado direto sem passar por adaptar_pedido),
    # cai no padrao global do .env.
    kits_por_caixa = pedido.get("kits_por_caixa") or config.KITS_POR_CAIXA

    # Um pedido pode ter VARIOS modelos de kit diferentes (ver
    # pedidos_service.py -> _analisar_itens, descoberto no pedido 5652: 4
    # modelos numa nota so). Cada modelo vira caixas SEPARADAS -- nunca
    # mistura kits de modelos diferentes na mesma caixa -- mas a numeracao
    # de caixa continua em sequencia unica pro pedido inteiro (confirmado
    # com o Mayke: "tudo junto, porem separados por kits"). Se o pedido nao
    # trouxer "grupos_kits" (ex: chamada antiga/direta), trata
    # "quantidadeKits" como um unico grupo, pra manter compatibilidade.
    grupos_kits = pedido.get("grupos_kits")
    if not grupos_kits:
        quantidade_total = int(pedido.get("quantidadeKits", 0))
        grupos_kits = [{"nome": "", "quantidade": quantidade_total}] if quantidade_total > 0 else []

    caixas = []
    for grupo in grupos_kits:
        caixas.extend(_dividir_em_caixas(grupo.get("quantidade", 0), kits_por_caixa))
    if not caixas:
        raise ValueError(f"Pedido {pedido_id} sem quantidade de kits valida (>0) em nenhum grupo.")

    diretorio = diretorio or config.OUTPUT_DIR
    diretorio.mkdir(exist_ok=True, parents=True)

    largura = config.LABEL_WIDTH_MM * mm
    altura = config.LABEL_HEIGHT_MM * mm
    total_caixas = len(caixas)
    slug_id = _slugify(pedido_id)

    # Ver comentario em config.py: a pagina do PDF sai em RETRATO (rotacionada
    # por dentro) ou PAISAGEM (sem rotacao), dependendo da Orientacao
    # configurada no driver da impressora no Windows.
    retrato = config.LABEL_ORIENTACAO_IMPRESSORA != "paisagem"
    pagesize = (altura, largura) if retrato else (largura, altura)

    caminho = diretorio / f"etiqueta_{slug_id}.pdf"
    c = canvas.Canvas(str(caminho), pagesize=pagesize)

    girar_180 = getattr(config, "LABEL_GIRAR_180", False)

    etiquetas = []
    for i, kits_nesta_caixa in enumerate(caixas, start=1):
        if retrato:
            c.saveState()
            if config.LABEL_ROTACAO_GRAUS >= 0:
                c.translate(altura, 0)
            else:
                c.translate(0, largura)
            c.rotate(config.LABEL_ROTACAO_GRAUS)
            _desenhar_etiqueta(c, largura, altura, pedido_id, cliente, data_str, kits_nesta_caixa, i, total_caixas)
            c.restoreState()
        elif girar_180:
            # Mesma forma de pagina (deitada), so vira o conteudo de cabeca
            # pra baixo -- ver comentario de LABEL_GIRAR_180 em config.py.
            c.saveState()
            c.translate(largura, altura)
            c.rotate(180)
            _desenhar_etiqueta(c, largura, altura, pedido_id, cliente, data_str, kits_nesta_caixa, i, total_caixas)
            c.restoreState()
        else:
            _desenhar_etiqueta(c, largura, altura, pedido_id, cliente, data_str, kits_nesta_caixa, i, total_caixas)
        c.showPage()

        etiquetas.append({
            "caminho": caminho,
            "pedido_id": pedido_id,
            "cliente": cliente,
            "indice": i,
            "total_caixas": total_caixas,
            "kits": kits_nesta_caixa,
            "label_id": f"{slug_id}_caixa{i:02d}",
            "pagina": i - 1,
        })

    c.save()
    return etiquetas
