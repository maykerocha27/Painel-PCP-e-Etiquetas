"""Gera o arquivo .xlsx final a partir do template_roteiro_cozinha.xlsx +
dos dados ja processados por roteiro_service.py.

Estrategia pra aba "Lançamento": so escreve nas colunas A:C (Nº / Item /
Quantidade) -- exatamente como a instrucao "Como usar" da aba "Resumo
Picking" do proprio Diogo descreve ("Cole o roteiro na aba Lançamento,
colunas A:C"). Todas as formulas (pao/carne/queijo, Resumo Picking,
IMPRESSAO) ja existem no template e recalculam sozinhas.

COLUNA "RÓTULO" (15/09/2026): o Diogo notou que o código do rótulo (que já
aparecia no painel web) não vinha no arquivo Excel -- o painel e o Excel
usam pipelines de escrita diferentes (dashboard.py escreve o JSON da tela;
este arquivo escreve o .xlsx), e o Excel nunca tinha sido atualizado com
essa coluna. Escrevo o código na coluna AL (a próxima livre depois de todas
as colunas de classificação pão/carne/queijo, que vão até AK) em vez de
inserir uma coluna no meio -- inserir/deslocar colunas quebraria as
referências fixas (tipo $B5, N$4) usadas nas fórmulas de pão/carne/queijo
que já existem prontas no template. As colunas D:M (INICIO/TERMINO/ROTULOS/
PÃO/FRIOS/...) são um bloco de cabeçalho único pro turno inteiro (mescladas
nas linhas 2-4), não uma coluna por item -- por isso não servem pro rótulo,
que é por lanche.

COLUNA "RÓTULO" TAMBÉM NA FRENTE, COLUNA F (17/09/2026): a coluna F era
parte do bloco de cabeçalho único (mesclada F2:F4, rótulo "ROTULOS", pra
anotação manual de quem tá na cozinha -- era a antiga "PARADAS", só o texto
tinha sido trocado a pedido do Diogo). Só que ele queria era o código do
rótulo aparecendo automaticamente ali, bem visível do lado do Item/
Quantidade, sem precisar rolar até a coluna AL. F2:F4 foi desmesclado no
template e a coluna F virou uma coluna normal por item (cabeçalho em F4,
mesmo estilo de A4/B4/C4) -- o valor é o mesmo código já calculado pra
coluna AL, só duplicado aqui pra ficar mais visível. AL continua existindo
(não removi, pra não quebrar quem já usa/imprime a partir dali).

FÓRMULA VIVA (17/09/2026): o Diogo não quis um valor fixo calculado pelo
Python -- quis que a coluna Rótulo fosse uma fórmula de verdade do Excel,
que recalcula sozinha se o texto do Item mudar (igual as fórmulas de
pão/carne/queijo que já existiam). Isso foi construído assim:

  - Colunas auxiliares ocultas AM:AP na aba Lançamento (uma por linha,
    5 a 504, já gravadas no template): AM tira acento/maiúsculo do Item
    (e já troca "Muçarela" por "Mussarela"), AN acha o "tipo de pão" (por
    palavra-chave, mesma prioridade do rotulo_service.extrair_tipo_pao),
    AO pega o texto depois de "com" e devolve os recheios entre vírgulas
    (ex: ",MUSSARELA,PRESUNTO,"), AP conta quantos recheios tem.
  - A coluna AL (e a F, que só copia "=AL{linha}") usa SUMPRODUCT pra
    achar, na aba "Rótulos (ref)", a linha cujo Tipo de Pão + Qtd de
    recheios batem E cujos recheios estão TODOS contidos no texto do
    Item -- e só aceita se achar EXATAMENTE uma linha (senão fica em
    branco, igual ao Python faz com ambiguidade).
  - A aba "Rótulos (ref)" é reescrita do zero a cada roteiro gerado, por
    `_preencher_referencia_rotulos()` -- os dados vêm de
    `rotulo_service.exportar_combinacoes()`, que usa a MESMA leitura e
    normalização (acento, "Muçarela"→"Mussarela") já testada em Python.
    Ou seja: a fórmula só faz o "parsing" do texto do Item; quem decide
    o que é uma combinação válida continua sendo o Python, só que agora
    o resultado vira uma TABELA (não um valor já calculado).
  - Isso só funciona pra combinações com até 4 recheios (hoje o máximo
    real na planilha é 3) e depende da aba "Rótulos (ref)" ter menos de
    REF_ROTULOS_ULTIMA_LINHA combinações (hoje 399 de folga, tem ~195).
    Se a Qualidade cadastrar muitas combinações novas, pode precisar
    aumentar esse limite (aqui E nas fórmulas do template).
"""
import io
from copy import copy, deepcopy
from datetime import datetime

import openpyxl
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from . import config
from . import picking_service
from . import roteiro_service
from . import rotulo_service

COL_ROTULO_LANCAMENTO = 38  # coluna AL -- ver nota "COLUNA RÓTULO" acima
COL_ROTULO_FRENTE = 6  # coluna F -- duplicata do rótulo, perto do Item/Quantidade

# Aba de referência que alimenta a fórmula viva da coluna Rótulo (ver nota
# "FÓRMULA VIVA" no topo do arquivo). Layout: A=Tipo de Pão, B=Qtd de
# recheios, C:F=até 4 recheios (hoje o máximo real é 3, sobra 1 de folga),
# G=Código. As linhas/colunas aqui têm que bater com as fórmulas gravadas no
# template_roteiro_cozinha.xlsx (colunas AM:AP e AL da aba Lançamento) --
# se mudar um lado, tem que mudar o outro.
REF_ROTULOS_ABA = "Rótulos (ref)"
REF_ROTULOS_PRIMEIRA_LINHA = 2
REF_ROTULOS_ULTIMA_LINHA = 400
REF_ROTULOS_MAX_TOKENS = 4

CABECALHO_FONT = Font(bold=True, color="FFFFFF")
CABECALHO_FILL = PatternFill("solid", fgColor="4472C4")
TOTAL_FONT = Font(bold=True)


def _formatar_data_entrega(iso_str):
    if not iso_str:
        return ""
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "")).strftime("%d/%m/%Y")
    except ValueError:
        return iso_str


def _valor_data_cabecalho(data_inicio_str: str, data_fim_str: str = None):
    """Devolve um datetime (dia unico -- mantem a formatacao DD/MM/AAAA da
    celula) ou um texto "DD/MM/AAAA a DD/MM/AAAA" quando o periodo abrange
    mais de um dia."""
    if data_fim_str and data_fim_str != data_inicio_str:
        return f"{data_inicio_str} a {data_fim_str}"
    return datetime.strptime(data_inicio_str, "%d/%m/%Y")


def _preencher_referencia_rotulos(wb):
    """Escreve na aba "Rótulos (ref)" a lista atual de combinações
    pão+recheios -> código (lida agora mesmo da SKUs Rotuladas.xlsx via
    rotulo_service), pra fórmula viva da coluna Rótulo usar como tabela de
    apoio. Reescreve tudo do zero a cada geração de roteiro, então sempre
    reflete a planilha de rótulos mais recente -- só a lógica da fórmula
    (como ler o texto do Item) é fixa no template."""
    if REF_ROTULOS_ABA not in wb.sheetnames:
        return  # template antigo, sem a aba -- fórmula não vai achar nada, mas não quebra
    ws = wb[REF_ROTULOS_ABA]

    ultima_linha_com_dado = max(ws.max_row, REF_ROTULOS_ULTIMA_LINHA)
    for linha in range(REF_ROTULOS_PRIMEIRA_LINHA, ultima_linha_com_dado + 1):
        for col in range(1, 2 + REF_ROTULOS_MAX_TOKENS + 1):
            ws.cell(row=linha, column=col, value=None)

    combinacoes = rotulo_service.exportar_combinacoes()
    linha = REF_ROTULOS_PRIMEIRA_LINHA
    for combinacao in combinacoes:
        if linha > REF_ROTULOS_ULTIMA_LINHA:
            print(f"Aviso (xlsx_writer): mais de {REF_ROTULOS_ULTIMA_LINHA - REF_ROTULOS_PRIMEIRA_LINHA + 1} "
                  f"combinações de rótulo -- aumente REF_ROTULOS_ULTIMA_LINHA (aqui e no template).")
            break
        ws.cell(row=linha, column=1, value=combinacao["tipo"])
        ws.cell(row=linha, column=2, value=len(combinacao["tokens"]))
        for i, token in enumerate(combinacao["tokens"][:REF_ROTULOS_MAX_TOKENS]):
            ws.cell(row=linha, column=3 + i, value=token)
        ws.cell(row=linha, column=2 + REF_ROTULOS_MAX_TOKENS + 1, value=combinacao["codigo"])
        linha += 1


def _preencher_lancamento(wb, data_inicio_str: str, cozinha_agregado: dict, nome_roteiro: str, data_fim_str: str = None):
    ws = wb["Lançamento"]
    valor_data = _valor_data_cabecalho(data_inicio_str, data_fim_str)
    ws["B2"] = valor_data
    ws["B3"] = nome_roteiro

    # Agrupa por modelo de pão (Simples com Simples, Integral com Integral,
    # etc. -- pedido do Diogo em 08/09/2026) e, dentro de cada pão, do maior
    # pro menor volume.
    itens_ordenados = roteiro_service.agrupar_e_ordenar_cozinha(cozinha_agregado)

    # Cabeçalho da coluna de rótulo -- estilo igual ao de A4/B4/C4 (mesmo
    # "olhar" da tabela principal, já que essa coluna é conceitualmente
    # parte dela, só que separada fisicamente pra não mexer nas fórmulas).
    cel_cabecalho = ws.cell(row=4, column=COL_ROTULO_LANCAMENTO, value="Rótulo")
    _copiar_estilo(ws["A4"], cel_cabecalho)
    ws.column_dimensions[get_column_letter(COL_ROTULO_LANCAMENTO)].width = 12

    # Duplicata na coluna F, perto do Item/Quantidade (17/09/2026) -- ver nota
    # "COLUNA RÓTULO TAMBÉM NA FRENTE" no topo do arquivo. O cabeçalho já foi
    # trocado direto no template (F2:F4 desmesclado, F4="Rótulo"), aqui só
    # garante o mesmo estilo caso o template mude de novo.
    _copiar_estilo(ws["A4"], ws["F4"])

    # Tabela de referência pra fórmula viva do Rótulo (ver nota "FÓRMULA VIVA"
    # no topo do arquivo) -- precisa estar atualizada ANTES de escrever os
    # itens, mas a ordem não importa de fato (as fórmulas só recalculam
    # quando o Excel abre/recalcula o arquivo).
    _preencher_referencia_rotulos(wb)

    # Congela Nº/Item/Quantidade (colunas A:C) e o cabeçalho (linhas 1:4) --
    # como o Rótulo ficou lá na coluna AL (ver nota no topo do arquivo), sem
    # isso dava pra rolar a tela pra direita e perder de vista qual item é
    # qual (foi o que aconteceu com o Diogo -- "ainda não esta aparecendo",
    # 15/09/2026: a coluna já estava lá, só longe demais pra notar).
    ws.freeze_panes = "D5"

    row = 5
    for numero, item in enumerate(itens_ordenados, start=1):
        ws.cell(row=row, column=1, value=numero)
        ws.cell(row=row, column=2, value=item["item"])
        ws.cell(row=row, column=3, value=item["quantidade"])
        # Rótulo (colunas F e AL) NÃO é mais escrito aqui -- é fórmula viva
        # do próprio template (ver nota "FÓRMULA VIVA" no topo do arquivo),
        # calculada a partir do texto em B{row} + a aba "Rótulos (ref)".
        row += 1

    # NAO escrever uma linha "TOTAL" aqui: a aba "Lançamento" do template ja
    # tem o total pronto em C3 ("=SUM(C5:C504)", com o rotulo "Total" em C2)
    # e cada linha de 5 a 504 ja tem formulas pre-prontas (pao/carne/queijo,
    # colunas N em diante) que tratam B="" como linha vazia. Escrever um
    # texto tipo "TOTAL" numa linha dentro desse intervalo faria o C3 contar
    # essa linha DUAS vezes (ela ja está dentro de C5:C504) e a formula da
    # coluna N classificaria o texto "TOTAL" como "Revisar" por engano. O
    # total dos lanches na aba Lançamento ja aparece pronto em C3 -- so o
    # dashboard web (sem esse template) precisava da linha de total manual.
    if "IMPRESSAO" in wb.sheetnames:
        wsi = wb["IMPRESSAO"]
        wsi["B2"] = valor_data
        wsi["B3"] = nome_roteiro

    return len(itens_ordenados)


def _clonar_imagem(img):
    """Duplica uma imagem (openpyxl Image) ja ancorada numa aba, pra poder
    colar a mesma logo numa aba nova -- wb.copy_worksheet() não copia
    imagens (limitação do openpyxl), então sem isso a aba "Roteiro
    Casadinho" (clonada da "Lançamento", ver _criar_aba_casadinho) ficava
    sem o logo da KLE."""
    dados = img.ref
    dados.seek(0)
    buffer = io.BytesIO(dados.read())
    dados.seek(0)
    nova = XLImage(buffer)
    nova.anchor = deepcopy(img.anchor)
    return nova


# Colunas da aba "Lançamento" que não fazem sentido no "Roteiro Casadinho":
# classificação por PÃO/carne/queijo (N:AK) e as colunas auxiliares da
# fórmula viva do Rótulo (F, AL:AP) -- ver notas "FÓRMULA VIVA"/"COLUNA
# RÓTULO" no topo do arquivo. Limpas na cópia pra aba não ficar com
# fórmulas "Revisar"/lixo visual sem propósito num roteiro que é só a soma
# dos recheios, sem pão.
_CASADINHO_COLUNAS_LIMPAR = [COL_ROTULO_FRENTE] + list(range(14, 43))  # F, N..AP


def _criar_aba_casadinho(wb, data_inicio_str: str, cozinha_agregado: dict, nome_roteiro: str, data_fim_str: str = None):
    """Cria a aba "Roteiro Casadinho" (pedido do Diogo, 20/10/2026): mesmo
    cabeçalho visual da aba "Lançamento" (logo, Início/Término, Data/
    Roteiro/Total, bloco PÃO/FRIOS/FRIOS/HOUVE TROCA DO LOTE?/LOTE 2°/
    HORARIO DA TROCA), mas as linhas de dado (Nº/Item/Quantidade) somam só
    pela COMBINAÇÃO DE RECHEIOS dos lanches (ver roteiro_service.
    agrupar_e_ordenar_casadinho), ignorando o pão por completo.

    IMPORTANTE: clona a aba "Lançamento" ORIGINAL do template -- ainda sem
    nenhum dado escrito -- pra herdar automaticamente logo/estilos/merges/
    larguras de coluna sem precisar redigitar nada na mão. Por isso esta
    função PRECISA ser chamada ANTES de _preencher_lancamento (que já
    escreve as linhas do roteiro normal e o freeze_panes na aba
    "Lançamento" de verdade -- clonar depois copiaria esses dados junto)."""
    if "Roteiro Casadinho" in wb.sheetnames:
        del wb["Roteiro Casadinho"]

    origem = wb["Lançamento"]
    ws = wb.copy_worksheet(origem)
    ws.title = "Roteiro Casadinho"

    for img in origem._images:
        ws.add_image(_clonar_imagem(img))

    for linha in range(4, origem.max_row + 1):
        for coluna in _CASADINHO_COLUNAS_LIMPAR:
            # ws.cell(row=..., column=..., value=None) NAO limpa a celula --
            # o openpyxl trata value=None como "nao informei valor" (so
            # devolve a celula existente, sem alterar). Precisa atribuir
            # .value = None de verdade.
            ws.cell(row=linha, column=coluna).value = None

    ws["A1"] = "ROTEIRO CASADINHO"
    valor_data = _valor_data_cabecalho(data_inicio_str, data_fim_str)
    ws["B2"] = valor_data
    ws["B3"] = nome_roteiro
    ws.freeze_panes = "D5"

    itens_casadinho = roteiro_service.agrupar_e_ordenar_casadinho(cozinha_agregado)
    row = 5
    for numero, item in enumerate(itens_casadinho, start=1):
        ws.cell(row=row, column=1, value=numero)
        ws.cell(row=row, column=2, value=item["item"])
        ws.cell(row=row, column=3, value=item["quantidade"])
        row += 1

    # Move a aba pra logo depois da "Lançamento" -- fica fácil de achar
    # junto com o resto do roteiro, em vez de aparecer lá no fim da lista.
    atual = wb.sheetnames.index("Roteiro Casadinho")
    desejado = wb.sheetnames.index("Lançamento") + 1
    wb.move_sheet("Roteiro Casadinho", offset=desejado - atual)

    return len(itens_casadinho)


def _criar_aba_montagem(wb, data_inicio_str: str, montagem_kits: list, montagem_outros: list, data_fim_str: str = None):
    if "Roteiro Montagem" in wb.sheetnames:
        del wb["Roteiro Montagem"]
    ws = wb.create_sheet("Roteiro Montagem")

    ws["A1"] = "ROTEIRO DE MONTAGEM"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Data:"
    valor_data = _valor_data_cabecalho(data_inicio_str, data_fim_str)
    ws["B2"] = valor_data
    if isinstance(valor_data, datetime):
        ws["B2"].number_format = "DD/MM/YYYY"

    # --- Tabela 1: kits a montar, por pedido ---
    ws["A4"] = "KITS A MONTAR (por pedido)"
    ws["A4"].font = Font(bold=True)
    # "Início"/"Término" (14/09/2026, pedido do Diogo): colunas em branco, de
    # preenchimento manual por quem for montar -- pra anotar o horário que
    # começou e terminou de montar aquele pedido. Não vem do Maxiprod.
    headers = ["Pedido", "Cliente", "Data Entrega", "Código", "Kit", "Quantidade", "Observação", "Início", "Término"]
    header_row = 5
    for col, titulo in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=titulo)
        cell.font = CABECALHO_FONT
        cell.fill = CABECALHO_FILL

    row = header_row + 1
    montagem_kits_ordenados = sorted(
        montagem_kits, key=lambda k: (str(k["numero"]), k["kit"])
    )
    for k in montagem_kits_ordenados:
        ws.cell(row=row, column=1, value=k["numero"])
        ws.cell(row=row, column=2, value=k["cliente"])
        ws.cell(row=row, column=3, value=_formatar_data_entrega(k["entrega_data"]))
        ws.cell(row=row, column=4, value=k.get("codigo_kit") or "")
        ws.cell(row=row, column=5, value=k["kit"])
        ws.cell(row=row, column=6, value=k["quantidade"])
        observacoes = []
        if k.get("sem_lanche"):
            observacoes.append("Sem lanche (só complementos)")
        if k.get("revisar"):
            observacoes.append("Revisar (composição real não confirmada)")
        if observacoes:
            ws.cell(row=row, column=7, value=" / ".join(observacoes))
        row += 1

    total_kits_row = row
    ws.cell(row=total_kits_row, column=5, value="TOTAL").font = TOTAL_FONT
    if row > header_row + 1:
        ws.cell(row=total_kits_row, column=6,
                value=f"=SUM(F{header_row + 1}:F{total_kits_row - 1})").font = TOTAL_FONT
    else:
        ws.cell(row=total_kits_row, column=6, value=0).font = TOTAL_FONT

    # --- Tabela 2: outros itens (embalagem/combo) por pedido ---
    outros_header_row = total_kits_row + 3
    ws.cell(row=outros_header_row - 1, column=1, value="OUTROS ITENS (embalagem/combo)").font = Font(bold=True)
    headers2 = ["Pedido", "Cliente", "Item", "Quantidade"]
    for col, titulo in enumerate(headers2, start=1):
        cell = ws.cell(row=outros_header_row, column=col, value=titulo)
        cell.font = CABECALHO_FONT
        cell.fill = CABECALHO_FILL

    row = outros_header_row + 1
    montagem_outros_ordenados = sorted(
        montagem_outros, key=lambda k: (str(k["numero"]), k["item"])
    )
    for o in montagem_outros_ordenados:
        ws.cell(row=row, column=1, value=o["numero"])
        ws.cell(row=row, column=2, value=o["cliente"])
        ws.cell(row=row, column=3, value=o["item"])
        ws.cell(row=row, column=4, value=o["quantidade"])
        row += 1

    for col, width in zip("ABCDEFGHI", [12, 34, 16, 14, 55, 12, 28, 12, 12]):
        ws.column_dimensions[col].width = width

    qtd_kits_sem_lanche = sum(1 for k in montagem_kits if k.get("sem_lanche"))
    qtd_kits_revisar = sum(1 for k in montagem_kits if k.get("revisar"))
    return (len(montagem_kits), sum(k["quantidade"] for k in montagem_kits),
            qtd_kits_sem_lanche, qtd_kits_revisar)


def _criar_aba_resumo(wb, data_inicio_str: str, total_pedidos, total_lanches, total_kits,
                       qtd_pedidos_sem_producao, qtd_kits_sem_lanche, qtd_kits_revisar, nome_roteiro,
                       data_fim_str: str = None, qtd_pedidos_ignorados: int = 0):
    if "Resumo Geral" in wb.sheetnames:
        del wb["Resumo Geral"]
    ws = wb.create_sheet("Resumo Geral", 0)  # deixa como primeira aba

    ws["A1"] = "RESUMO DO ROTEIRO PCP"
    ws["A1"].font = Font(bold=True, size=14)
    linhas = [
        ("Data", _valor_data_cabecalho(data_inicio_str, data_fim_str)),
        ("Roteiro", nome_roteiro),
        ("Pedidos aprovados no periodo", total_pedidos),
        ("Pedidos ignorados (nao aprovados: cancelado/rascunho/aguardando)", qtd_pedidos_ignorados),
        ("Pedidos sem lanche/kit (so outros itens)", qtd_pedidos_sem_producao),
        ("Total de lanches a produzir (cozinha)", total_lanches),
        ("Total de kits a montar", total_kits),
        ("  dos quais, kits sem lanche (so complementos)", qtd_kits_sem_lanche),
        ("  dos quais, kits pra revisar (composição não confirmada)", qtd_kits_revisar),
    ]
    for i, (rotulo, valor) in enumerate(linhas, start=3):
        ws.cell(row=i, column=1, value=rotulo).font = Font(bold=True)
        c = ws.cell(row=i, column=2, value=valor)
        if isinstance(valor, datetime):
            c.number_format = "DD/MM/YYYY"

    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 20


def _copiar_estilo(origem, destino):
    """Copia o 'padrão de cores' (fonte, preenchimento, borda, alinhamento,
    formato) de uma célula já existente pra outra -- é assim que o bloco
    novo de Secos/Sucos fica visualmente igual ao "SEPARAR NO PICKING" de
    frios/pães que já existe na aba IMPRESSAO, sem redigitar cor na mão."""
    destino.font = copy(origem.font)
    destino.fill = copy(origem.fill)
    destino.border = copy(origem.border)
    destino.alignment = copy(origem.alignment)
    destino.number_format = origem.number_format


def _preencher_impressao_picking_secos_sucos(wb, secos: list, sucos: list, frutas: list = None):
    """Acrescenta, na aba IMPRESSAO, um bloco pra picking de SECOS, SUCOS e
    FRUTAS -- mesmo padrão visual do bloco "SEPARAR NO PICKING" de frios/pães
    que já existe ali (título com fundo escuro, cabeçalho de colunas verde,
    linhas de dado com borda fina, caixa "Observação geral" amarela no
    final). Esse bloco é escrito com VALORES (não fórmula) porque, ao
    contrário de frios/pães (sempre os mesmos nomes, vindos da aba Resumo
    Picking), a lista de secos/sucos/frutas muda a cada período -- vem da
    composição real dos kits daquela busca. Frutas entrou em 09/09/2026
    (existia na composição desde o início, só não estava sendo mostrada em
    lugar nenhum)."""
    frutas = frutas or []
    if "IMPRESSAO" not in wb.sheetnames:
        return
    ws = wb["IMPRESSAO"]

    estilo_titulo = ws["A4"]
    estilos_coluna = [ws["A5"], ws["B5"], ws["C5"], ws["D5"]]
    estilos_dado = [ws["A6"], ws["B6"], ws["C6"], ws["D6"]]
    estilo_obs = ws["A29"]

    linha = ws.max_row + 3

    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=4)
    for col in range(1, 5):
        _copiar_estilo(estilo_titulo, ws.cell(row=linha, column=col))
    ws.cell(row=linha, column=1, value="SEPARAR NO PICKING — SECOS, SUCOS E FRUTAS")
    linha += 1

    for col, rotulo in enumerate(["ITEM", "QUANTIDADE", "OK", "OBSERVAÇÃO"], start=1):
        _copiar_estilo(estilos_coluna[col - 1], ws.cell(row=linha, column=col))
        ws.cell(row=linha, column=col, value=rotulo)
    linha += 1

    def _escrever_bloco(itens, linha):
        if not itens:
            for col in range(1, 5):
                _copiar_estilo(estilos_dado[col - 1], ws.cell(row=linha, column=col))
            ws.cell(row=linha, column=1, value="(nenhum confirmado no período)")
            return linha + 1
        for it in itens:
            for col in range(1, 5):
                _copiar_estilo(estilos_dado[col - 1], ws.cell(row=linha, column=col))
            ws.cell(row=linha, column=1, value=it["item"])
            ws.cell(row=linha, column=2, value=it["quantidade"])
            linha += 1
        return linha

    linha = _escrever_bloco(secos, linha)
    linha += 1  # linha em branco separando secos de sucos (igual ao padrão frios/pães da aba)
    linha = _escrever_bloco(sucos, linha)
    linha += 1  # linha em branco separando sucos de frutas
    linha = _escrever_bloco(frutas, linha)

    linha += 2
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=4)
    for col in range(1, 5):
        _copiar_estilo(estilo_obs, ws.cell(row=linha, column=col))
    ws.cell(row=linha, column=1, value="Observação geral:")


def gerar_arquivo(data_str: str, dados: dict, nome_roteiro: str = "Roteiro 1", output_path=None, data_fim_str: str = None):
    """Monta o .xlsx final (Resumo Geral + Roteiro Montagem novos, Lançamento
    preenchido) a partir do template e devolve o Path do arquivo gerado.

    data_str / data_fim_str: DD/MM/AAAA. Se data_fim_str for None ou igual a
    data_str, trata como um unico dia (comportamento antigo, sem quebra de
    compatibilidade)."""
    wb = openpyxl.load_workbook(config.TEMPLATE_PATH)

    # Precisa vir ANTES de _preencher_lancamento -- clona a aba "Lançamento"
    # ainda sem nenhum dado (ver nota na função).
    qtd_itens_casadinho = _criar_aba_casadinho(wb, data_str, dados["cozinha_agregado"], nome_roteiro, data_fim_str)

    qtd_itens_cozinha = _preencher_lancamento(wb, data_str, dados["cozinha_agregado"], nome_roteiro, data_fim_str)
    qtd_kits_distintos, total_kits, qtd_kits_sem_lanche, qtd_kits_revisar = _criar_aba_montagem(
        wb, data_str, dados["montagem_kits"], dados["montagem_outros"], data_fim_str
    )
    total_lanches = sum(dados["cozinha_agregado"].values())

    _criar_aba_resumo(
        wb, data_str,
        total_pedidos=dados["total_pedidos"],
        total_lanches=total_lanches,
        total_kits=total_kits,
        qtd_pedidos_sem_producao=len(dados["pedidos_sem_producao"]),
        qtd_kits_sem_lanche=qtd_kits_sem_lanche,
        qtd_kits_revisar=qtd_kits_revisar,
        nome_roteiro=nome_roteiro,
        data_fim_str=data_fim_str,
        qtd_pedidos_ignorados=len(dados.get("pedidos_ignorados_estado") or []),
    )

    picking = picking_service.calcular_picking(dados)
    _preencher_impressao_picking_secos_sucos(wb, picking["secos"], picking["sucos"], picking.get("frutas"))

    if output_path is None:
        dia_inicio = datetime.strptime(data_str, "%d/%m/%Y")
        if data_fim_str and data_fim_str != data_str:
            dia_fim = datetime.strptime(data_fim_str, "%d/%m/%Y")
            nome_arquivo = f"Roteiro PCP {dia_inicio.strftime('%Y-%m-%d')}_a_{dia_fim.strftime('%Y-%m-%d')}.xlsx"
        else:
            nome_arquivo = f"Roteiro PCP {dia_inicio.strftime('%Y-%m-%d')}.xlsx"
        output_path = config.OUTPUT_DIR / nome_arquivo

    wb.save(output_path)
    return output_path, {
        "qtd_itens_cozinha": qtd_itens_cozinha,
        "qtd_itens_casadinho": qtd_itens_casadinho,
        "qtd_kits_distintos": qtd_kits_distintos,
        "total_lanches": total_lanches,
        "total_kits": total_kits,
    }
