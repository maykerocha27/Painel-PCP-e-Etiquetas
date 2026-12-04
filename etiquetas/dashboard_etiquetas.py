"""
Dashboard local (roda no seu PC) pra visualizar e imprimir as etiquetas de
caixa geradas a partir dos pedidos do Maxiprod.

Uso:
    python dashboard.py

Depois abre no navegador: http://127.0.0.1:5000

O servidor escuta em todas as interfaces de rede (0.0.0.0), entao outras
pessoas na MESMA rede local (Wi-Fi/cabo do escritorio) tambem conseguem
acessar pelo endereco de rede impresso no terminal ao iniciar (ex:
http://192.168.0.15:5000) -- util pra deixar um auxiliar imprimir etiquetas
sem precisar mexer no seu PC. A impressora continua sendo acionada AQUI
neste computador (e' ele que fala com a 4BARCODE via USB), entao esta
maquina e o `python dashboard.py` precisam continuar ligados e rodando
enquanto a outra pessoa usa.
"""
import io
import socket
from pathlib import Path

from flask import Blueprint, request, jsonify, send_file, Response

from . import config
from .pedidos_service import buscar_e_gerar_etiquetas

bp = Blueprint("etiquetas", __name__)

# Estado da ultima busca, em memoria (dashboard e uso local/pessoal, um usuario por vez).
# label_id -> {"caminho": Path, "pedido_id":..., "cliente":..., "indice":..., "total_caixas":..., "kits":...}
ETIQUETAS_ATUAIS = {}


def _thumb_png_bytes(caminho_pdf: Path, pagina: int = 0) -> bytes:
    import fitz  # PyMuPDF — import aqui pra o resto do dashboard funcionar mesmo se faltar instalar
    doc = fitz.open(str(caminho_pdf))
    pagina_obj = doc.load_page(pagina)
    # zoom 2x pra ficar nítido em telas de alta resolução
    pix = pagina_obj.get_pixmap(matrix=fitz.Matrix(2, 2))
    dados = pix.tobytes("png")
    doc.close()
    return dados


@bp.route("/etiquetas")
def index():
    return Response(PAGINA_HTML, mimetype="text/html")


@bp.route("/api/buscar")
def api_buscar():
    data_str = request.args.get("data", "").strip()
    if not data_str:
        return jsonify({"erro": "Informe uma data no formato DD/MM/AAAA."}), 400

    try:
        config.validar_config()
    except SystemExit as e:
        return jsonify({"erro": str(e)}), 500

    try:
        resultado = buscar_e_gerar_etiquetas(data_str)
    except Exception as e:
        return jsonify({"erro": f"Erro ao buscar/gerar etiquetas: {e}"}), 500

    ETIQUETAS_ATUAIS.clear()
    grupos = {}  # pedido_id -> {"pedido_id", "cliente", "total_caixas", "kits_total", "caixas": [...]}
    for et in resultado["etiquetas"]:
        ETIQUETAS_ATUAIS[et["label_id"]] = et
        grupo = grupos.setdefault(et["pedido_id"], {
            "pedido_id": et["pedido_id"],
            "cliente": et["cliente"],
            "total_caixas": et["total_caixas"],
            "kits_total": 0,
            "caixas": [],
        })
        grupo["kits_total"] += et["kits"]
        grupo["caixas"].append({
            "label_id": et["label_id"],
            "indice": et["indice"],
            "kits": et["kits"],
        })

    return jsonify({
        "total_pedidos": resultado["total_pedidos"],
        "pedidos_pulados": resultado["pedidos_pulados"],
        "avisos": resultado.get("avisos", []),
        "clientes": list(grupos.values()),
    })


@bp.route("/api/thumb/<label_id>.png")
def api_thumb(label_id):
    et = ETIQUETAS_ATUAIS.get(label_id)
    if not et:
        return "Etiqueta nao encontrada", 404
    dados = _thumb_png_bytes(et["caminho"], et.get("pagina", 0))
    resp = send_file(io.BytesIO(dados), mimetype="image/png")
    # ATUALIZADO em 08/10: sem isso, o navegador pode mostrar uma miniatura
    # ANTIGA em cache mesmo depois de regenerar o PDF com uma configuracao
    # diferente (ex: orientacao da etiqueta) -- a URL (/api/thumb/<label_id>.png)
    # nao muda entre buscas, entao o navegador reusa a imagem velha sem
    # perguntar de novo pro servidor. Forcando "no cache" aqui, toda vez que
    # a pagina pede a miniatura ela vem fresca do PDF atual.
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp


@bp.route("/api/pdf/<label_id>.pdf")
def api_pdf(label_id):
    et = ETIQUETAS_ATUAIS.get(label_id)
    if not et:
        return "Etiqueta nao encontrada", 404
    return send_file(str(et["caminho"]), mimetype="application/pdf")


@bp.route("/api/imprimir/<label_id>", methods=["POST"])
def api_imprimir(label_id):
    et = ETIQUETAS_ATUAIS.get(label_id)
    if not et:
        return jsonify({"erro": "Etiqueta nao encontrada"}), 404
    try:
        from .print_label import imprimir_pdf
        imprimir_pdf(et["caminho"])
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
    return jsonify({"ok": True})


@bp.route("/api/imprimir-todas", methods=["POST"])
def api_imprimir_todas():
    if not ETIQUETAS_ATUAIS:
        return jsonify({"erro": "Nenhuma etiqueta gerada ainda. Busque uma data primeiro."}), 400
    # Varios "label_id" (caixas) apontam pro MESMO arquivo PDF (um arquivo por
    # pedido/cliente, com uma pagina por caixa) -- imprime cada arquivo uma
    # unica vez, senao as etiquetas de um mesmo cliente seriam enviadas pra
    # impressora repetidas vezes.
    arquivos_unicos = {}
    for et in ETIQUETAS_ATUAIS.values():
        arquivos_unicos[str(et["caminho"])] = et["caminho"]

    enviadas = 0
    try:
        from .print_label import imprimir_pdf
        for caminho in arquivos_unicos.values():
            imprimir_pdf(caminho)
            enviadas += 1
    except Exception as e:
        return jsonify({"erro": str(e), "enviadas_antes_do_erro": enviadas}), 500
    return jsonify({"ok": True, "enviadas": enviadas})


PAGINA_HTML = """
<!doctype html>
<html lang="pt-br">
<head>
<meta charset="utf-8">
<title>Etiquetas de Caixa — Maxiprod</title>
<style>
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif;
    margin: 0; padding: 24px; background: #f4f5f7; color: #1a1a1a;
  }
  h1 { font-size: 20px; margin: 0 0 16px; }
  .barra {
    display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
    background: #fff; padding: 14px 16px; border-radius: 10px;
    border: 1px solid #e2e4e8; margin-bottom: 20px;
  }
  .barra input[type=text] {
    padding: 8px 10px; border: 1px solid #cbd0d8; border-radius: 6px; font-size: 14px; width: 130px;
  }
  button {
    padding: 8px 14px; border-radius: 6px; border: 1px solid #cbd0d8;
    background: #fff; cursor: pointer; font-size: 14px;
  }
  button.primario { background: #1a1a1a; color: #fff; border-color: #1a1a1a; }
  button.imprimir-todas { background: #0b6b3a; color: #fff; border-color: #0b6b3a; }
  button:disabled { opacity: 0.5; cursor: default; }
  #status { font-size: 13px; color: #555; margin-left: auto; }
  #erro { color: #b3261e; font-size: 13px; margin-top: 8px; width: 100%; }
  .resumo { font-size: 13px; color: #555; margin-bottom: 16px; }
  .avisos { font-size: 13px; color: #8a5a00; background: #fff6e0; border: 1px solid #f0d58c;
            border-radius: 6px; padding: 8px 12px; margin-bottom: 16px; white-space: pre-line; }
  .grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: 16px;
  }
  .card {
    background: #fff; border: 1px solid #e2e4e8; border-radius: 10px;
    overflow: hidden; display: flex; flex-direction: column;
  }
  .card .miniaturas {
    display: flex; flex-wrap: wrap; gap: 6px; padding: 10px;
    border-bottom: 1px solid #e2e4e8; background: #fafafa;
  }
  .card .mini {
    display: flex; flex-direction: column; align-items: center; gap: 2px;
    text-decoration: none; color: #666; font-size: 10px;
  }
  .card .mini img {
    width: 90px; border: 1px solid #e2e4e8; border-radius: 4px; background: #fff; display: block;
  }
  .card .info { padding: 10px 12px; font-size: 13px; }
  .card .info b { font-size: 14px; }
  .card .acoes { padding: 0 12px 12px; }
  .card .acoes button { width: 100%; }
  .card.enviado { border-color: #0b6b3a; }
  .card .msg-ok { color: #0b6b3a; font-size: 12px; padding: 0 12px 10px; }
</style>
</head>
<body>
  <h1>Etiquetas de Caixa — Maxiprod</h1>

  <div class="barra">
    <label for="data">Data de entrega:</label>
    <input type="text" id="data" placeholder="DD/MM/AAAA">
    <button class="primario" id="btnBuscar">Buscar e gerar</button>
    <button class="imprimir-todas" id="btnImprimirTodas" disabled>Imprimir todas</button>
    <span id="status"></span>
    <div id="erro"></div>
  </div>

  <div class="resumo" id="resumo"></div>
  <div class="avisos" id="avisos" hidden></div>
  <div class="grid" id="grid"></div>

<script>
function hojeFormatado() {
  const d = new Date();
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  return `${dd}/${mm}/${d.getFullYear()}`;
}
document.getElementById('data').value = hojeFormatado();

function setStatus(msg) { document.getElementById('status').textContent = msg || ''; }
function setErro(msg) { document.getElementById('erro').textContent = msg || ''; }

async function buscar() {
  const data = document.getElementById('data').value.trim();
  setErro('');
  if (!data) { setErro('Informe uma data.'); return; }

  setStatus('Buscando pedidos e gerando etiquetas...');
  document.getElementById('btnBuscar').disabled = true;
  document.getElementById('btnImprimirTodas').disabled = true;
  document.getElementById('grid').innerHTML = '';
  document.getElementById('resumo').textContent = '';
  const avisosEl0 = document.getElementById('avisos');
  avisosEl0.textContent = '';
  avisosEl0.hidden = true;

  try {
    const resp = await fetch(`/api/buscar?data=${encodeURIComponent(data)}`);
    const json = await resp.json();
    if (!resp.ok) { setErro(json.erro || 'Erro desconhecido.'); setStatus(''); return; }

    renderizar(json);
    setStatus('');
  } catch (e) {
    setErro('Erro de conexao com o dashboard: ' + e);
    setStatus('');
  } finally {
    document.getElementById('btnBuscar').disabled = false;
  }
}

function renderizar(json) {
  const resumo = document.getElementById('resumo');
  const totalEtiquetas = json.clientes.reduce((soma, g) => soma + g.caixas.length, 0);
  let texto = `${json.total_pedidos} pedido(s) encontrado(s) — ${totalEtiquetas} etiqueta(s) em ${json.clientes.length} arquivo(s) (um arquivo por cliente).`;
  if (json.pedidos_pulados && json.pedidos_pulados.length) {
    texto += ` (${json.pedidos_pulados.length} pedido(s) pulado(s) por nao ter quantidade de kits: ${json.pedidos_pulados.join(', ')})`;
  }
  resumo.textContent = texto;

  const avisosEl = document.getElementById('avisos');
  if (json.avisos && json.avisos.length) {
    avisosEl.textContent = '⚠ ' + json.avisos.join('\\n⚠ ');
    avisosEl.hidden = false;
  } else {
    avisosEl.textContent = '';
    avisosEl.hidden = true;
  }

  const grid = document.getElementById('grid');
  grid.innerHTML = '';

  if (!json.clientes.length) {
    document.getElementById('btnImprimirTodas').disabled = true;
    return;
  }
  document.getElementById('btnImprimirTodas').disabled = false;

  for (const grupo of json.clientes) {
    const card = document.createElement('div');
    card.className = 'card';
    card.id = `card-${grupo.pedido_id}`;

    const miniaturas = grupo.caixas.map(cx => `
      <a href="/api/pdf/${cx.label_id}.pdf#page=${cx.indice}" target="_blank" class="mini">
        <img src="/api/thumb/${cx.label_id}.png?v=${Date.now()}" alt="Caixa ${cx.indice}">
        <span>${String(cx.indice).padStart(2,'0')}/${String(grupo.total_caixas).padStart(2,'0')}</span>
      </a>
    `).join('');

    card.innerHTML = `
      <div class="miniaturas">${miniaturas}</div>
      <div class="info">
        <b>${grupo.pedido_id}</b><br>
        ${grupo.cliente || '<i>sem cliente</i>'}<br>
        ${grupo.kits_total} kits em ${grupo.total_caixas} caixa(s)
      </div>
      <div class="acoes">
        <button onclick="imprimirCliente('${grupo.pedido_id}', '${grupo.caixas[0].label_id}')">
          Imprimir todas as ${grupo.total_caixas} etiqueta(s) deste cliente
        </button>
      </div>
    `;
    grid.appendChild(card);
  }
}

const TEXTO_BOTAO_CLIENTE = 'Imprimir todas as etiqueta(s) deste cliente';

async function imprimirCliente(pedidoId, labelIdRepresentativo) {
  // Todas as caixas de um mesmo pedido/cliente ficam no MESMO arquivo PDF —
  // imprimir a partir de qualquer uma delas ja manda o arquivo inteiro (todas
  // as paginas/caixas) pra impressora em um unico trabalho.
  // O botao continua habilitado depois de imprimir -- pode clicar de novo
  // pra reimprimir a mesma etiqueta quantas vezes precisar (ex: deu problema
  // na impressora, rasgou a etiqueta, etc).
  const card = document.getElementById(`card-${pedidoId}`);
  const btn = card.querySelector('button');
  btn.disabled = true;
  btn.textContent = 'Enviando...';
  try {
    const resp = await fetch(`/api/imprimir/${labelIdRepresentativo}`, { method: 'POST' });
    const json = await resp.json();
    if (!resp.ok) {
      setErro(json.erro || 'Erro ao imprimir.');
      btn.textContent = TEXTO_BOTAO_CLIENTE;
      return;
    }
    card.classList.add('enviado');
    btn.textContent = 'Enviado ✓ — clique pra imprimir de novo';
  } catch (e) {
    setErro('Erro ao imprimir: ' + e);
    btn.textContent = TEXTO_BOTAO_CLIENTE;
  } finally {
    btn.disabled = false;
  }
}

async function imprimirTodas() {
  setErro('');
  const btn = document.getElementById('btnImprimirTodas');
  btn.disabled = true;
  setStatus('Enviando todos os arquivos (um por cliente) para a impressora...');
  try {
    const resp = await fetch('/api/imprimir-todas', { method: 'POST' });
    const json = await resp.json();
    if (!resp.ok) { setErro(json.erro || 'Erro ao imprimir.'); setStatus(''); return; }
    setStatus(`${json.enviadas} arquivo(s) (um por cliente) enviado(s) para a impressora. Pode clicar de novo pra reimprimir tudo.`);
    document.querySelectorAll('.card').forEach(c => c.classList.add('enviado'));
    document.querySelectorAll('.card button').forEach(b => { b.textContent = 'Enviado ✓ — clique pra imprimir de novo'; });
  } catch (e) {
    setErro('Erro ao imprimir: ' + e);
    setStatus('');
  } finally {
    btn.disabled = false;
  }
}

document.getElementById('btnBuscar').addEventListener('click', buscar);
document.getElementById('btnImprimirTodas').addEventListener('click', imprimirTodas);
document.getElementById('data').addEventListener('keydown', (e) => { if (e.key === 'Enter') buscar(); });
</script>
</body>
</html>
"""


def _ip_local() -> str:
    """Descobre o IP deste PC na rede local (nao faz nenhuma conexao de
    verdade, so usa um socket UDP pra perguntar ao sistema operacional qual
    interface seria usada pra sair na rede)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "SEU_IP_LOCAL"
    finally:
        s.close()


# Este modulo agora e um Blueprint, registrado pelo app.py unificado --
# nao roda mais sozinho com "python dashboard_etiquetas.py" (isso era so no
# dashboard.py original, standalone, no PC local).
