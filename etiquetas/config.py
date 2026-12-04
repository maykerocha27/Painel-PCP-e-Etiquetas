"""Carrega configuracao do arquivo .env local. Nunca commitar o .env de verdade.

ATUALIZADO em 08/10: alem do .env compartilhado (sincronizado via OneDrive,
igual em todos os PCs), cada PC pode ter um arquivo de config LOCAL que
sobrescreve qualquer valor do .env -- pensado pra configuracoes que mudam de
PC pra PC (nome da impressora, orientacao da etiqueta) sem precisar editar o
.env compartilhado (que afetaria todo mundo) nem usar `setx` (variavel de
ambiente do Windows -- funciona, mas so e enxergada por uma janela de
terminal aberta DEPOIS do comando, o que confunde muita gente e ja causou
bastante retrabalho aqui).

Esse arquivo local fica em:
    %LOCALAPPDATA%\\ProjetoEtiqueta\\local_config.env
(ou seja, dentro da pasta pessoal do Windows desse PC -- NAO fica dentro da
pasta do projeto, entao nunca sincroniza pelo OneDrive, e cada PC tem o seu
proprio, independente).

Pra usar: cria esse arquivo (pode ser com o Bloco de Notas) com uma linha
por configuracao que precisa ser DIFERENTE nesse PC especifico, no formato
CHAVE=valor, por exemplo:
    PRINTER_NAME=4BARCODE AUXILIAR
    LABEL_ORIENTACAO_IMPRESSORA=paisagem

Depois de criar ou editar esse arquivo, so precisa fechar e abrir de novo o
`python dashboard.py` (nao precisa mexer em terminal/variavel de ambiente/
reiniciar o PC -- o arquivo e lido direto do disco toda vez que o programa
inicia).
"""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

LOCAL_CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "ProjetoEtiqueta" / "local_config.env"
if LOCAL_CONFIG_PATH.exists():
    # override=True: o que estiver nesse arquivo local GANHA do .env compartilhado.
    load_dotenv(LOCAL_CONFIG_PATH, override=True)

MAXIPROD_API_URL = os.getenv("MAXIPROD_API_URL", "https://api.maxiprod.com.br/graphql")
MAXIPROD_API_TOKEN = os.getenv("MAXIPROD_API_TOKEN", "")

PRINTER_NAME = os.getenv("PRINTER_NAME", "")
LABEL_WIDTH_MM = float(os.getenv("LABEL_WIDTH_MM", "105"))
LABEL_HEIGHT_MM = float(os.getenv("LABEL_HEIGHT_MM", "70.5"))
KITS_POR_CAIXA = int(os.getenv("KITS_POR_CAIXA", "25"))

# A pagina do PDF pode ser gerada de duas formas, pra bater com a
# Orientacao configurada no driver da impressora (Preferencias de impressao
# > Configuracao de pagina > Orientacao):
#   "paisagem" (padrao): a pagina do PDF sai deitada (mais larga que alta),
#       sem nenhuma rotacao -- usar com a Orientacao do driver da impressora
#       configurada como "Paisagem".
#   "retrato": a pagina do PDF sai no formato RETRATO (mais alta que larga),
#       com o CONTEUDO desenhado rotacionado por dentro pra continuar lendo
#       na horizontal -- usar com a Orientacao do driver configurada como
#       "Retrato".
LABEL_ORIENTACAO_IMPRESSORA = os.getenv("LABEL_ORIENTACAO_IMPRESSORA", "paisagem").strip().lower()

# So usado quando LABEL_ORIENTACAO_IMPRESSORA=retrato. Se a etiqueta sair de
# cabeca pra baixo ou espelhada, troque pra "-90" no .env (ou vice-versa).
LABEL_ROTACAO_GRAUS = int(os.getenv("LABEL_ROTACAO_GRAUS", "90"))

# NOVO em 08/10: giro de 180 graus (etiqueta de cabeca pra baixo) continua
# com a MESMA forma de pagina (deitada), entao funciona com
# LABEL_ORIENTACAO_IMPRESSORA=paisagem tambem (diferente do giro de 90/-90
# acima, que precisa trocar a forma da pagina pra retrato). Usado numa
# impressora especifica (PC do auxiliar) onde nem paisagem nem retrato
# (com 90 ou -90) saiam certos -- sinal de que o driver dessa impressora
# pode estar fazendo alguma rotacao propria por conta dele. Padrao False
# (desligado) -- NAO mexe no comportamento de nenhum outro PC a nao ser
# que seja ligado explicitamente no local_config.env desse PC especifico.
LABEL_GIRAR_180 = os.getenv("LABEL_GIRAR_180", "").strip().lower() in ("1", "true", "sim", "yes")

OUTPUT_DIR = BASE_DIR / "etiquetas_geradas"
OUTPUT_DIR.mkdir(exist_ok=True)


def validar_config():
    erros = []
    if not MAXIPROD_API_TOKEN:
        erros.append(
            "MAXIPROD_API_TOKEN nao definido. Copie .env.example para .env e preencha o token."
        )
    if not PRINTER_NAME:
        erros.append(
            "PRINTER_NAME nao definido. Veja o nome exato em Configuracoes > Impressoras e scanners do Windows."
        )
    if erros:
        raise SystemExit("Configuracao incompleta:\n- " + "\n- ".join(erros))
