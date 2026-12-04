"""
Calcula o "Picking" do período -- quanto separar de cada insumo (pães,
frios/recheios, secos e sucos) pra dar conta do roteiro de cozinha +
montagem gerado. Pedido do Diogo em 08/09/2026: ter isso direto no
dashboard, por período, sem precisar abrir o Excel.

- Pães: total por modelo de pão (mesma classificação do roteiro de
  cozinha -- roteiro_service.identificar_pao).
- Frios/Recheios: mesma conta da aba "Resumo Picking" do template (soma
  quantas fatias de cada frio entram no período procurando o nome dele no
  texto do lanche, converte pra kg usando o peso por fatia, aplica a
  margem de segurança e divide pelo peso de 1 peça do frio -- os
  parâmetros, "Base Pesos", continuam sendo os mesmos que o Diogo já
  ajusta na planilha, lidos direto do template pra não duplicar o número
  em dois lugares).
- Secos, Sucos e Frutas: totais dos complementos secos (código COM...),
  bebidas (código BEB...) e frutas (código FRU...) que vêm de dentro da
  composição real dos KITs -- isso não existia na aba "Resumo Picking" do
  Excel (que só cobria pão e frios), é novo aqui no dashboard. Frutas foi
  ligada em 09/09/2026 (existia na composição desde o início, mas só
  secos/sucos tinham sido conectados antes).
"""
import math
import re

import openpyxl

from . import config
from . import roteiro_service

# Mesma lista/ordem de frios da aba "Resumo Picking" (coluna A) do template.
INGREDIENTES_FRIOS = [
    "Mussarela", "Queijo Prato", "Parmesão", "Provolone", "Presunto",
    "Mortadela", "Peito de Peru", "Salame", "Lombo", "Requeijão",
    "Cheddar", "Cream Cheese",
    # Adicionados em 14/10/2026 -- essas "pastas" nao apareciam no Picking
    # do Periodo porque nao tinham entrada propria nessa lista (reportado
    # pelo Diogo: "nao esta vindo pasta de atum, pasta de frango, pasta de
    # alho poro"). OBS: ainda nao tem peso/peca cadastrado na aba "Base
    # Pesos" do template -- entao ate alguem preencher isso la, essas 3
    # linhas vao aparecer com fatias/kg certos mas sem "peças p/ picking"
    # (fica em branco).
    "Pasta de Atum", "Pasta de Frango", "Pasta de Alho Poró",
]


def _carregar_parametros_base_pesos():
    """Lê direto da aba 'Base Pesos' do template: peso (kg) de 1 peça de
    cada frio, peso por fatia (g) e fator de segurança -- os mesmos
    parâmetros que o Diogo já ajusta na planilha ("Ajuste pesos quando
    necessário"), sem duplicar esse número aqui no código."""
    wb = openpyxl.load_workbook(config.TEMPLATE_PATH, data_only=True)
    ws = wb["Base Pesos"]
    pesos_por_peca = {}
    for row in range(2, ws.max_row + 1):
        nome = ws.cell(row=row, column=1).value
        peso = ws.cell(row=row, column=2).value
        if nome and peso:
            pesos_por_peca[str(nome)] = float(peso)
    peso_por_fatia_g = ws["E2"].value or 20
    fator_seguranca = ws["E3"].value or 0.05
    return pesos_por_peca, float(peso_por_fatia_g), float(fator_seguranca)


def _contem(texto: str, palavra: str) -> bool:
    return roteiro_service._normalizar(palavra) in roteiro_service._normalizar(texto)


# Padrao "PASTA DE <algo>" dentro do texto do lanche ja normalizado (maiuscula
# e sem acento) -- para quando a lista INGREDIENTES_FRIOS ja esta desatualizada.
_PADRAO_PASTA = re.compile(r"PASTA DE ([A-Z ]+?)(?= E |$)")


def _detectar_pastas_nao_cadastradas(cozinha_agregado: dict) -> dict:
    """Rede de seguranca pro bug que ja aconteceu 2x (14/10/2026): uma
    "Pasta de <algo>" nova entra no cardapio e nao bate com nenhuma palavra
    da lista INGREDIENTES_FRIOS, entao sai do Picking de Frios sem ninguem
    notar. Em vez de simplesmente ignorar, qualquer "Pasta de X" do texto
    do lanche que ainda nao esteja cadastrada cai numa linha "Revisar" --
    mesma ideia do "Revisar" que ja existe pro Picking de Paes."""
    nao_cadastradas = {}
    for texto, quantidade in cozinha_agregado.items():
        texto_norm = roteiro_service._normalizar(texto)
        for match in _PADRAO_PASTA.finditer(texto_norm):
            nome_candidato = "Pasta de " + match.group(1).strip().title()
            if any(_contem(nome_candidato, ingrediente) for ingrediente in INGREDIENTES_FRIOS):
                continue  # ja cadastrada -- calcular_picking_frios ja soma essa.
            nao_cadastradas[nome_candidato] = nao_cadastradas.get(nome_candidato, 0) + quantidade
    return nao_cadastradas


def calcular_picking_paes(cozinha_agregado: dict):
    """Total de pão por modelo (Simples, Integral, Parmesão...) -- mesmo
    agrupamento do roteiro de cozinha, resumido num número por pão."""
    totais = {}
    for texto, quantidade in cozinha_agregado.items():
        pao = roteiro_service.identificar_pao(texto)
        totais[pao] = totais.get(pao, 0) + quantidade
    return [
        {"item": nome, "quantidade": totais[nome]}
        for nome in roteiro_service.ORDEM_PAO if nome in totais
    ]


def calcular_picking_frios(cozinha_agregado: dict):
    """Total de frios/recheios, já convertido em 'peças p/ picking' (mesma
    conta da aba Resumo Picking do template)."""
    pesos_por_peca, peso_por_fatia_g, fator_seguranca = _carregar_parametros_base_pesos()

    itens = []
    for ingrediente in INGREDIENTES_FRIOS:
        qtd_fatias = sum(
            quantidade for texto, quantidade in cozinha_agregado.items()
            if _contem(texto, ingrediente)
        )
        if not qtd_fatias:
            continue
        peso_total_kg = qtd_fatias * peso_por_fatia_g / 1000
        kg_por_peca = pesos_por_peca.get(ingrediente)
        pecas_picking = math.ceil((peso_total_kg * (1 + fator_seguranca)) / kg_por_peca) if kg_por_peca else None
        itens.append({
            "item": ingrediente,
            "fatias": qtd_fatias,
            "peso_total_kg": round(peso_total_kg, 2),
            "kg_por_peca": kg_por_peca,
            "pecas_picking": pecas_picking,
        })

    # Rede de seguranca: "Pasta de X" nova que o cardapio ganhou e que ainda
    # nao esta em INGREDIENTES_FRIOS cai aqui em vez de simplesmente desaparecer.
    for nome_candidato, qtd_fatias in _detectar_pastas_nao_cadastradas(cozinha_agregado).items():
        peso_total_kg = qtd_fatias * peso_por_fatia_g / 1000
        itens.append({
            "item": f"Revisar: {nome_candidato}",
            "fatias": qtd_fatias,
            "peso_total_kg": round(peso_total_kg, 2),
            "kg_por_peca": None,
            "pecas_picking": None,
        })

    itens.sort(key=lambda i: i["peso_total_kg"], reverse=True)
    return itens


def _agregado_para_lista(agregado: dict):
    return [
        {"item": texto, "quantidade": quantidade}
        for texto, quantidade in sorted(agregado.items(), key=lambda kv: kv[1], reverse=True)
    ]


def calcular_picking(dados: dict):
    """Monta o picking completo do período a partir do dict devolvido por
    roteiro_service.buscar_e_processar: pães, frios/recheios, secos, sucos
    e frutas."""
    return {
        "paes": calcular_picking_paes(dados["cozinha_agregado"]),
        "frios": calcular_picking_frios(dados["cozinha_agregado"]),
        "secos": _agregado_para_lista(dados.get("secos_agregado") or {}),
        "sucos": _agregado_para_lista(dados.get("sucos_agregado") or {}),
        "frutas": _agregado_para_lista(dados.get("frutas_agregado") or {}),
    }
