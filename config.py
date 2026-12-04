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
# Aponta direto pro arquivo mestre no OneDrive (não uma cópia local), pra
# nunca ficar desatualizado quando a Qualidade adicionar um rótulo novo. Se
# o caminho mudar de máquina pra máquina, é só sobrescrever no .env.
SKUS_ROTULADAS_PATH = Path(os.getenv(
    "SKUS_ROTULADAS_PATH",
    r"C:\Users\KLE-NTB-009\OneDrive - Kit Lanche Express\4. Supply Chain\2. Produção\2. Qualidade"
    r"\1. Nutrição\2. Documentos dos Rótulos\Rótulos Prontos\SKUs Rotuladas.xlsx",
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
