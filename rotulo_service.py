"""
Casa cada lanche do Roteiro de Cozinha com o número do rótulo, lendo a
planilha "SKUs Rotuladas.xlsx" (mantida pela Qualidade/Nutrição em
config.SKUS_ROTULADAS_PATH).

Como a planilha é organizada (aba "Referencia - Cozinha")
-----------------------------------------------------------
9 blocos de colunas lado a lado, um por modelo de pão (Parmesão, Simples,
Gergelim, Milho, Integral, Batata, Australiano, Mini Brioche, Multigrãos/Pão
de Forma). Cada bloco tem, na mesma linha:

    TIPO DE PÃO | CÓDIGO | COMPOSIÇÃO - PADRÃO | CÓDIGO* | COMPOSIÇÃO - SECUNDÁRIA

CORREÇÃO (14/09/2026): não existe uma coluna separada "CÓDIGO RÓTULO" na
planilha real (o Diogo confirmou -- "o numero do rotulo é o codigo mesmo").
O número do rótulo É o valor da própria coluna CÓDIGO (pra composição
padrão) ou CÓDIGO* (pra composição secundária) -- não tem coluna "pronta ou
não"; todo SKU cadastrado na planilha já tem seu código/rótulo.

Casamento lanche -> linha da planilha
---------------------------------------
O texto do lanche no roteiro (ex: "Baguete Simples com Presunto e
Mussarela", já sem o prefixo MONT/KIT) é comparado por (a) o modelo de pão
("Baguete Simples" -> grupo "SIMPLES") e (b) o CONJUNTO dos recheios (sem se
importar com a ordem, maiúsculas/acento ou pequenas variações de grafia tipo
"Muçarela"/"Mussarela") contra a COMPOSIÇÃO - PADRÃO e a COMPOSIÇÃO -
SECUNDÁRIA de cada linha daquele grupo. Quando bate com exatamente uma
linha/variante, devolve o CÓDIGO (ou CÓDIGO*) daquela linha -- esse é o
número do rótulo.

Se não bater com nenhuma linha (lanche não cadastrado na planilha ainda,
grafia muito diferente) ou bater com mais de uma (ambiguidade -- duas linhas
com os mesmos recheios), devolve None e o lanche aparece sem sufixo de
rótulo no dashboard, sem quebrar nada. Avisos de ambiguidade são só
impressos no terminal, pra não atrapalhar o uso normal.
"""
import re
import unicodedata

import openpyxl

from . import config

ABA = "Referencia - Cozinha"

# Sinônimos/variações de grafia encontradas na planilha (mesma coisa escrita
# de jeito diferente) -- mapeadas pra uma forma única antes de comparar.
_SINONIMOS = {
    "MUCARELA": "MUSSARELA",  # "Muçarela" e "Mussarela" são o mesmo queijo
}

# Palavra-chave -> nome do grupo "TIPO DE PÃO" na planilha. Ordem importa
# (mais específico primeiro), mesma ideia do roteiro_service.ORDEM_PAO, mas
# à parte porque aqui também precisamos reconhecer Mini Brioche e Pão de
# Forma, que não entram no agrupamento por pão do Roteiro de Cozinha.
_REGRAS_TIPO_PAO = [
    ("PAO DE FORMA INTEGRAL", "PÃO DE F. INTE."),
    ("PAO DE F. INTE", "PÃO DE F. INTE."),
    ("PAO DE FORMA", "PÃO DE FORMA"),
    ("MINI BRIOCHE", "MINI BRIOCHE"),
    ("BAGUETE GERGELIM", "GERGELIM"),
    ("BAGUETE COCO", "COCO"),
    ("BAGUETE DE MILHO", "MILHO"),
    ("BAGUETE MILHO", "MILHO"),
    ("BAGUETE SIMPLES", "SIMPLES"),
    ("BAGUETE TRADICIONAL", "SIMPLES"),
    ("BAGUETE AUSTRALIANO", "AUSTRALIANO"),
    ("BAGUETE AUSTRALIANA", "AUSTRALIANO"),
    ("BAGUETE PARMES", "PARMESÃO"),
    ("BAGUETE INTEGRAL", "INTEGRAL"),
    ("BAGUETE MULTIGR", "MULTIGRÃOS"),
    ("BAGUETE MULTIGRA", "MULTIGRÃOS"),
    ("BAGUETE BATATA", "BATATA"),
]

_CACHE = {"caminho": None, "indice": None, "avisou_erro": False}


def _normalizar(texto: str) -> str:
    """Maiusculas e sem acento (mesmo criterio do roteiro_service)."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return texto.upper().strip()


def _normalizar_tipo_pao(valor) -> str:
    return _normalizar(str(valor or ""))


def _normalizar_recheio(texto: str) -> str:
    n = _normalizar(texto)
    n = re.sub(r"\s+", " ", n).strip()
    return _SINONIMOS.get(n, n)


def extrair_tipo_pao(texto_item: str):
    """Devolve o nome do grupo (ex: 'SIMPLES', 'MINI BRIOCHE') a partir do
    texto do lanche, ou None se nao reconhecer nenhum modelo.

    BUG CORRIGIDO (14/09/2026): alguns nomes de grupo em _REGRAS_TIPO_PAO tem
    acento (ex: 'PARMESÃO', 'MULTIGRÃOS', 'PÃO DE FORMA') pra ficar legivel
    na lista, mas o TIPO DE PÃO lido da planilha passa por _normalizar_tipo_pao
    (que tira acento) antes de virar chave do indice. Sem normalizar aqui
    tambem, "PARMESÃO" (com acento, devolvido por esta funcao) nunca batia
    com "PARMESAO" (sem acento, chave do indice) -- por isso NENHUM lanche de
    pao com acento no nome do grupo (Parmesão, Multigrãos, Pão de Forma)
    conseguia rotulo, mesmo com a planilha e a coluna certas."""
    normalizado = _normalizar(texto_item)
    for chave, grupo in _REGRAS_TIPO_PAO:
        if chave in normalizado:
            return _normalizar(grupo)
    return None


def extrair_recheios(texto_item: str):
    """Devolve um frozenset com os recheios normalizados, a partir do texto
    do lanche (formato Maxiprod: '<Pão> com <recheio1> e <recheio2>[, ...]').
    Devolve frozenset vazio se nao achar ' com ' no texto."""
    partes = re.split(r"\bcom\b", texto_item or "", maxsplit=1, flags=re.IGNORECASE)
    if len(partes) < 2:
        return frozenset()
    recheios_texto = partes[1]
    recheios_texto = re.sub(r"\s+e\s+", ",", recheios_texto, flags=re.IGNORECASE)
    itens = [r.strip() for r in recheios_texto.split(",")]
    return frozenset(_normalizar_recheio(r) for r in itens if r.strip())


def _recheios_da_composicao(texto_composicao: str):
    """Mesma ideia de extrair_recheios, mas pro texto da planilha SKUs
    Rotuladas, formato '<Pão descritivo>, <recheio1>, <recheio2>, ...'
    (primeiro item e o pao, o resto sao os recheios)."""
    if not texto_composicao:
        return frozenset()
    itens = [i.strip() for i in str(texto_composicao).split(",")]
    itens = [i for i in itens if i]
    if len(itens) <= 1:
        return frozenset()
    return frozenset(_normalizar_recheio(r) for r in itens[1:])


def _ler_linha_cabecalho(ws, nomes_esperados):
    """Acha a primeira linha que contem TODOS os nomes esperados (cabecalho
    de algum bloco) e devolve os grupos de colunas encontrados: lista de
    dicts {nome_da_coluna: indice}, um por bloco de TIPO DE PÃO."""
    for linha in range(1, ws.max_row + 1):
        valores = {c: ws.cell(row=linha, column=c).value for c in range(1, ws.max_column + 1)}
        if "TIPO DE PÃO" not in valores.values():
            continue
        grupos = []
        grupo_atual = None
        for c in range(1, ws.max_column + 1):
            v = valores.get(c)
            if v == "TIPO DE PÃO":
                grupo_atual = {}
                grupos.append(grupo_atual)
            if grupo_atual is not None and v in nomes_esperados:
                grupo_atual.setdefault(v, c)
        # so mantem linha de cabecalho como referencia de colunas -- todas as
        # ocorrencias tem as mesmas colunas por bloco, entao a primeira ja
        # basta.
        grupos_completos = [g for g in grupos if "TIPO DE PÃO" in g and "CÓDIGO" in g]
        if grupos_completos:
            return grupos_completos
    return []


def _carregar_indice(caminho):
    """Le a planilha e monta o indice {(tipo_pao_norm, recheios_frozenset):
    codigo_rotulo_ou_None}. Colisoes (dois SKUs com os mesmos
    pao+recheios) ficam marcadas com valor "__AMBIGUO__" e geram aviso."""
    wb = openpyxl.load_workbook(caminho, data_only=True)
    ws = wb[ABA]

    nomes_colunas = {
        "TIPO DE PÃO", "CÓDIGO", "COMPOSIÇÃO - PADRÃO",
        "CÓDIGO*", "COMPOSIÇÃO - SECUNDÁRIA",
    }
    grupos = _ler_linha_cabecalho(ws, nomes_colunas)
    if not grupos:
        print("Aviso (rotulo_service): nao encontrei nenhum bloco de cabecalho "
              "reconhecivel em SKUs Rotuladas.xlsx -- rotulo nao vai aparecer no roteiro.")
        return {}

    indice = {}
    ambiguos = set()

    for grupo in grupos:
        col_tipo = grupo.get("TIPO DE PÃO")
        col_comp_padrao = grupo.get("COMPOSIÇÃO - PADRÃO")
        col_rotulo_padrao = grupo.get("CÓDIGO")  # o rótulo É o próprio código
        col_comp_sec = grupo.get("COMPOSIÇÃO - SECUNDÁRIA")
        col_rotulo_sec = grupo.get("CÓDIGO*")  # rótulo da composição secundária
        if not col_tipo or not col_comp_padrao:
            continue

        for linha in range(1, ws.max_row + 1):
            tipo_valor = ws.cell(row=linha, column=col_tipo).value
            if tipo_valor in (None, "TIPO DE PÃO", ""):
                continue
            tipo_norm = _normalizar_tipo_pao(tipo_valor)

            pares = [(col_comp_padrao, col_rotulo_padrao), (col_comp_sec, col_rotulo_sec)]
            for col_comp, col_rotulo in pares:
                if not col_comp:
                    continue
                comp_texto = ws.cell(row=linha, column=col_comp).value
                recheios = _recheios_da_composicao(comp_texto)
                if not recheios:
                    continue
                rotulo = ws.cell(row=linha, column=col_rotulo).value if col_rotulo else None
                rotulo = str(rotulo).strip() if rotulo not in (None, "") else None

                chave = (tipo_norm, recheios)
                if chave in indice and indice[chave] != rotulo:
                    ambiguos.add(chave)
                indice[chave] = rotulo if chave not in ambiguos else "__AMBIGUO__"

    for chave in ambiguos:
        indice[chave] = "__AMBIGUO__"
        print(f"Aviso (rotulo_service): mais de um SKU com o mesmo pão/recheios "
              f"em SKUs Rotuladas.xlsx ({chave[0]}, {sorted(chave[1])}) -- "
              f"rotulo ambiguo, nao vou mostrar nenhum pra esse lanche.")

    return indice


def _obter_indice():
    """Cacheia o indice em memoria, recarregando so se o caminho configurado
    mudou desde a ultima chamada (dashboard fica de pe por horas -- nao
    queremos ler o arquivo do OneDrive a cada linha do roteiro, mas tambem
    nao vale a pena inventar um mecanismo de "arquivo mudou" so pra isso;
    recarregar 1x por processo e suficiente pro uso normal)."""
    caminho = config.SKUS_ROTULADAS_PATH
    if _CACHE["indice"] is not None and _CACHE["caminho"] == caminho:
        return _CACHE["indice"]

    if not caminho.exists():
        if not _CACHE["avisou_erro"]:
            print(f"Aviso (rotulo_service): planilha SKUs Rotuladas.xlsx nao encontrada em "
                  f"{caminho} -- o roteiro vai funcionar normalmente, so sem o código do rótulo. "
                  f"Se o caminho estiver errado nesta máquina, defina SKUS_ROTULADAS_PATH no .env.")
            _CACHE["avisou_erro"] = True
        _CACHE["caminho"] = caminho
        _CACHE["indice"] = {}
        return {}

    try:
        indice = _carregar_indice(caminho)
        com_rotulo = sum(1 for v in indice.values() if v not in (None, "__AMBIGUO__"))
        print(f"rotulo_service: planilha lida com sucesso -- {len(indice)} combinação(ões) "
              f"pão/recheio cadastradas, {com_rotulo} com número de rótulo. "
              f"(Se esse número aparecer BAIXO/zero mesmo depois de uma correção, o processo do "
              f"dashboard provavelmente não foi reiniciado de verdade -- feche o terminal e rode "
              f"'python dashboard.py' de novo.)")
    except Exception as e:
        if not _CACHE["avisou_erro"]:
            print(f"Aviso (rotulo_service): erro lendo SKUs Rotuladas.xlsx ({e}) -- "
                  f"o roteiro vai funcionar normalmente, so sem o código do rótulo.")
            _CACHE["avisou_erro"] = True
        indice = {}

    _CACHE["caminho"] = caminho
    _CACHE["indice"] = indice
    return indice


def exportar_combinacoes(caminho=None):
    """Devolve a lista de combinações pão+recheios válidas (com código,
    sem ambiguidade) prontas pra virar a aba "Rótulos (ref)" do arquivo
    .xlsx -- cada item é {"tipo": ..., "tokens": [até 3 recheios,
    ordenados], "codigo": ...}. Usada por xlsx_writer.py pra alimentar a
    fórmula viva da coluna Rótulo (17/09/2026) -- a MESMA lógica de
    casamento (extrair_tipo_pao/extrair_recheios/_carregar_indice) que já
    é usada e testada aqui em Python; só o formato de saída muda, pra caber
    numa fórmula de planilha (que não tem frozenset).

    Se a planilha não existir ou não puder ser lida (ex: versão hospedada
    no Render, sem acesso ao caminho local do OneDrive), devolve lista
    vazia em vez de estourar erro -- o Excel ainda é gerado normalmente,
    só sem os códigos de rótulo preenchidos na aba "Rótulos (ref)"."""
    caminho = caminho or config.SKUS_ROTULADAS_PATH
    if not caminho.exists():
        print(f"Aviso (rotulo_service): planilha SKUs Rotuladas.xlsx nao encontrada em "
              f"{caminho} -- Excel vai ser gerado normalmente, so sem os codigos de rotulo.")
        return []
    try:
        indice = _carregar_indice(caminho)
    except Exception as e:
        print(f"Aviso (rotulo_service): erro lendo SKUs Rotuladas.xlsx ({e}) -- "
              f"Excel vai ser gerado normalmente, so sem os codigos de rotulo.")
        return []
    linhas = []
    for (tipo, recheios), codigo in indice.items():
        if codigo in (None, "__AMBIGUO__"):
            continue
        linhas.append({"tipo": tipo, "tokens": sorted(recheios), "codigo": codigo})
    return linhas


def buscar_rotulo(texto_item: str):
    """Devolve o código do rótulo (string) pro lanche `texto_item`, ou None
    se não achar SKU correspondente, o SKU ainda não tiver rótulo pronto, ou
    a planilha SKUs Rotuladas não estiver acessível."""
    tipo_pao = extrair_tipo_pao(texto_item)
    if tipo_pao is None:
        return None
    recheios = extrair_recheios(texto_item)
    if not recheios:
        return None

    indice = _obter_indice()
    rotulo = indice.get((tipo_pao, recheios))
    if rotulo == "__AMBIGUO__":
        return None
    return rotulo
