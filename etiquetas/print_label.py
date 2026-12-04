"""Versao HOSPEDADA (nuvem) do projeto de Etiquetas -- sem impressora USB
conectada aqui, diferente do dashboard local do PC do Mayke.

Mantem a MESMA assinatura de funcao que o print_label.py real (o
dashboard_etiquetas.py chama `from .print_label import imprimir_pdf`
exatamente igual nos dois casos), so que aqui ela nao imprime nada de
verdade -- devolve um erro amigavel, que o dashboard ja sabe mostrar na
tela sem quebrar.

A impressao fisica continua funcionando normalmente no dashboard local
(python dashboard.py no PC com a impressora 4BARCODE por USB) -- esse
arquivo so existe nesta copia hospedada, nunca substitui o de la.
"""


def imprimir_pdf(caminho):
    raise RuntimeError(
        "Impressao nao disponivel nesta versao hospedada (sem impressora "
        "conectada aqui). Para imprimir de verdade, use o dashboard local "
        "no PC onde a impressora 4BARCODE esta conectada via USB."
    )
