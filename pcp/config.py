"""Carrega configuracao do arquivo .env local. Nunca commitar o .env de verdade."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

MAXIPROD_API_URL = os.getenv("MAXIPROD_API_URL", "https://api.maxiprod.com.br/graphql")
MAXIPROD_API_TOKEN = os.getenv("MAXIPROD_API_TOKEN", "")

TEMPLATE_PATH = BASE_DIR / "template_roteiro_cozinha.xlsx"

OUTPUT_DIR = BASE_DIR / "roteiros_gerados"
OUTPUT_DIR.mkdir(exist_ok=True)

# Planilha "SKUs Rotuladas.xlsx" (mantida pela Qualidade/Nutrição) -- fonte do
# código de rótulo mostrado no Roteiro de Cozinha (ver rotulo_service.py).
# Por padrão usa a cópia que fica dentro desta pasta (pcp/SKUs Rotuladas.xlsx),
# pra funcionar tanto local quanto no servidor hospedado (Render). Quando a
# Qualidade atualizar os rótulos, é só subir a planilha nova aqui de novo.
# Se quiser apontar pra outro caminho (ex: o arquivo mestre no OneDrive,
# rodando só localmente), defina SKUS_ROTULADAS_PATH no .env.
SKUS_ROTULADAS_PATH = Path(os.getenv(
    "SKUS_ROTULADAS_PATH",
    str(BASE_DIR / "SKUs Rotuladas.xlsx"),
))


def validar_config():
    erros = []
    if not MAXIPROD_API_TOKEN:
        erros.append(
            "MAXIPROD_API_TOKEN nao definido. Copie .env.example para .env e preencha o token "
            "(pode usar o mesmo token do Projeto Etiqueta)."
        )
    if not TEMPLATE_PATH.exists():
        erros.append(f"Template nao encontrado: {TEMPLATE_PATH}")
    if erros:
        raise SystemExit("Configuracao incompleta:\n- " + "\n- ".join(erros))
