"""
App unificado (hospedado no Render) que junta os dois paineis num unico
site, com um menu lateral esquerdo fixo pra trocar entre eles:

  /pcp        -> Roteirista de PCP (roteiro de cozinha + montagem)
  /etiquetas  -> Etiquetas de Envio (visualizacao -- ver "print_label.py"
                 dentro da pasta etiquetas/, a impressao fisica real
                 continua so no PC do Mayke)

Os dashboards originais, standalone, no PC do Mayke NAO mudam em nada --
isso aqui e uma copia separada, so pra hospedagem.

Uso local (opcional, pra testar antes de subir):
    pip install -r requirements.txt
    python app.py
Depois abre http://127.0.0.1:8000

Em producao (Render), quem roda isso e o gunicorn, nao este arquivo
diretamente -- ver Start Command no DEPLOY.md.
"""
import os

from flask import Flask, Response, redirect, request

from pcp.dashboard_pcp import bp as pcp_bp
from etiquetas.dashboard_etiquetas import bp as etiquetas_bp

app = Flask(__name__)
app.register_blueprint(pcp_bp)
app.register_blueprint(etiquetas_bp)


# ---------------------------------------------------------------------
# Senha (HTTP Basic Auth) pro site inteiro -- so entra em vigor quando
# PAINEL_SENHA estiver definida (ex: variavel de ambiente no Render).
# Sem essa variavel (uso local, "python app.py" sem configurar nada),
# o site abre direto, sem pedir login nenhum.
PAINEL_USUARIO = os.getenv("PAINEL_USUARIO", "kle")
PAINEL_SENHA = os.getenv("PAINEL_SENHA", "")


@app.before_request
def _exigir_senha():
    if not PAINEL_SENHA:
        return
    auth = request.authorization
    if not auth or auth.username != PAINEL_USUARIO or auth.password != PAINEL_SENHA:
        return Response(
            "Acesso restrito. Informe usuario e senha.", 401,
            {"WWW-Authenticate": 'Basic realm="Paineis KLE"'},
        )


@app.route("/")
def home():
    return redirect("/pcp")


# ---------------------------------------------------------------------
# Menu lateral esquerdo: injetado em QUALQUER resposta HTML (das duas
# paginas), sem precisar reescrever o HTML de cada dashboard -- só insere
# um <div> fixo logo depois do <body> e um <style> que empurra o conteudo
# original pra direita (margin-left). APIs (JSON/PDF/PNG) não são tocadas.
_MENU_CSS = """
<style>
  #__menu_kle__ {
    position: fixed; top: 0; left: 0; bottom: 0; width: 176px;
    background: #17228A; color: #fff; z-index: 99999;
    display: flex; flex-direction: column; gap: 4px;
    padding: 20px 14px; font-family: 'Poppins','Inter',sans-serif;
    box-shadow: 2px 0 16px rgba(0,0,0,.18);
  }
  #__menu_kle__ .__titulo {
    font-size: 11px; text-transform: uppercase; letter-spacing: .08em;
    opacity: .6; margin: 2px 8px 14px;
  }
  #__menu_kle__ a {
    display: block; padding: 11px 13px; border-radius: 10px;
    color: #fff; text-decoration: none; font-size: 13.5px;
    font-weight: 500; opacity: .82;
  }
  #__menu_kle__ a:hover { background: rgba(255,255,255,.08); opacity: 1; }
  #__menu_kle__ a.__ativo { background: rgba(255,255,255,.18); opacity: 1; font-weight: 600; }
  body { margin-left: 176px !important; }
  @media (max-width: 760px) {
    #__menu_kle__ { position: static; width: auto; flex-direction: row; box-shadow: none; padding: 10px; }
    #__menu_kle__ .__titulo { display: none; }
    body { margin-left: 0 !important; }
  }
</style>
""".strip()


def _menu_html(ativo):
    def cls(nome):
        return ' class="__ativo"' if nome == ativo else ""
    return (
        '<div id="__menu_kle__">'
        '<div class="__titulo">Kit Lanche Express</div>'
        f'<a href="/pcp"{cls("pcp")}>Painel PCP</a>'
        f'<a href="/etiquetas"{cls("etiquetas")}>Etiquetas</a>'
        "</div>"
    )


@app.after_request
def _injetar_menu(response):
    if not response.content_type.startswith("text/html"):
        return response
    if request.path.startswith("/etiquetas"):
        ativo = "etiquetas"
    elif request.path.startswith("/pcp"):
        ativo = "pcp"
    else:
        return response
    corpo = response.get_data(as_text=True)
    if "<body>" not in corpo:
        return response
    injecao = _MENU_CSS + _menu_html(ativo)
    corpo = corpo.replace("<body>", "<body>" + injecao, 1)
    response.set_data(corpo)
    return response


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")), debug=False)
