"""
Dashboard local (roda no seu PC) do Roteirista de PCP -- busca os pedidos no
Maxiprod por um PERIODO de datas (data inicio / data fim) e monta na tela o
roteiro de cozinha (lanches a produzir) e o roteiro de montagem (kits por
pedido/cliente), sem precisar abrir planilha nenhuma.

Uso:
    python dashboard.py

Depois abre no navegador: http://127.0.0.1:5001

Roda na porta 5001 (nao 5000) de proposito -- assim da pra deixar este
dashboard e o do Projeto Etiqueta (que usa a porta 5000) rodando ao mesmo
tempo, cada um na sua janela do terminal, sem um brigar com o outro pela
mesma porta.

O servidor escuta em todas as interfaces de rede (0.0.0.0), entao outras
pessoas na MESMA rede local (Wi-Fi/cabo do escritorio) tambem conseguem
acessar pelo endereco de rede impresso no terminal ao iniciar (ex:
http://192.168.0.15:5001).

O roteiro tambem pode ser baixado como .xlsx (mesmo modelo/planilha de
sempre, com Base Pesos / Resumo Picking / IMPRESSAO) pelo botao "Baixar
Excel" -- mas a tela do dashboard ja e o resultado principal.
"""
import base64
import socket
from pathlib import Path

from flask import Blueprint, request, jsonify, send_file, Response

from . import config
from . import picking_service
from . import roteiro_service
from . import xlsx_writer

bp = Blueprint("pcp", __name__)

# Porta 5001 (nao 5000) de proposito -- o dashboard do Projeto Etiqueta usa a
# 5000, entao os dois dao pra rodar ao mesmo tempo, em janelas de terminal
# separadas, sem um brigar com o outro pela mesma porta.
PORTA = 5001

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _carregar_base64(nome_arquivo: str) -> str:
    """Le um arquivo da pasta assets/ e devolve o conteudo em base64, pra
    embutir direto no HTML (logo/favicon) sem depender de rota estatica
    separada -- se o arquivo nao existir (ex: pasta assets nao foi copiada
    junto), devolve vazio e o dashboard funciona normalmente, so sem a
    imagem."""
    caminho = ASSETS_DIR / nome_arquivo
    if not caminho.exists():
        return ""
    return base64.b64encode(caminho.read_bytes()).decode("ascii")


LOGO_KLE_B64 = _carregar_base64("logo_kle.png")
FAVICON_KLE_B64 = _carregar_base64("favicon_kle.png")

# Estado do ultimo roteiro gerado, em memoria (dashboard e uso local/pessoal,
# um usuario de cada vez) -- guardado pra o botao "Baixar Excel" nao precisar
# buscar tudo de novo no Maxiprod.
ULTIMO_ROTEIRO = {"dados": None, "data_inicio": None, "data_fim": None, "nome_roteiro": None}


@bp.route("/pcp")
def index():
    pagina = PAGINA_HTML.replace("__LOGO_KLE_B64__", LOGO_KLE_B64)
    pagina = pagina.replace("__FAVICON_KLE_B64__", FAVICON_KLE_B64)
    return Response(pagina, mimetype="text/html")


@bp.route("/api/gerar")
def api_gerar():
    data_inicio = request.args.get("inicio", "").strip()
    data_fim = request.args.get("fim", "").strip() or None
    nome_roteiro = request.args.get("roteiro", "").strip() or "Roteiro 1"

    if not data_inicio:
        return jsonify({"erro": "Informe a data de inicio no formato DD/MM/AAAA."}), 400

    try:
        config.validar_config()
    except SystemExit as e:
        return jsonify({"erro": str(e)}), 500

    try:
        dados = roteiro_service.buscar_e_processar(data_inicio, data_fim)
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400
    except Exception as e:
        return jsonify({"erro": f"Erro ao buscar/processar pedidos no Maxiprod: {e}"}), 500

    ULTIMO_ROTEIRO["dados"] = dados
    ULTIMO_ROTEIRO["data_inicio"] = data_inicio
    ULTIMO_ROTEIRO["data_fim"] = data_fim
    ULTIMO_ROTEIRO["nome_roteiro"] = nome_roteiro

    cozinha_agregado = dados["cozinha_agregado"]
    total_lanches = sum(cozinha_agregado.values())
    montagem_kits = dados["montagem_kits"]
    total_kits = sum(k["quantidade"] for k in montagem_kits)
    qtd_kits_sem_lanche = sum(1 for k in montagem_kits if k.get("sem_lanche"))
    qtd_kits_revisar = sum(1 for k in montagem_kits if k.get("revisar"))

    cozinha_lista = roteiro_service.agrupar_e_ordenar_cozinha(cozinha_agregado)
    # rotulo não entra mais aqui -- os lanches passaram a ser feitos fora, a
    # coluna de Rótulo (usada pra identificar o lanche na produção interna)
    # saiu da tabela de Roteiro de Cozinha do dashboard (ver renderizar() no
    # JS abaixo). Continua existindo em rotulo_service.py e no Excel (coluna
    # com fórmula viva), que não foram mexidos.

    montagem_kits_lista = sorted(montagem_kits, key=lambda k: (str(k["numero"]), k["kit"]))
    for k in montagem_kits_lista:
        k["entrega_data_fmt"] = _formatar_data_entrega(k.get("entrega_data"))

    montagem_outros_lista = sorted(dados["montagem_outros"], key=lambda o: (str(o["numero"]), o["item"]))

    picking = picking_service.calcular_picking(dados)

    return jsonify({
        "total_pedidos": dados["total_pedidos"],
        "total_pedidos_no_periodo": dados["total_pedidos_no_periodo"],
        "pedidos_ignorados_estado": dados["pedidos_ignorados_estado"],
        "pedidos_sem_producao": dados["pedidos_sem_producao"],
        "total_lanches": total_lanches,
        "total_kits": total_kits,
        "qtd_kits_sem_lanche": qtd_kits_sem_lanche,
        "qtd_kits_revisar": qtd_kits_revisar,
        "cozinha": cozinha_lista,
        "picking": picking,
        "montagem_kits": montagem_kits_lista,
        "montagem_outros": montagem_outros_lista,
    })


@bp.route("/api/excel")
def api_excel():
    if not ULTIMO_ROTEIRO["dados"]:
        return jsonify({"erro": "Gere um roteiro primeiro (nenhum roteiro em memoria ainda)."}), 400
    try:
        output_path, _resumo = xlsx_writer.gerar_arquivo(
            ULTIMO_ROTEIRO["data_inicio"],
            ULTIMO_ROTEIRO["dados"],
            nome_roteiro=ULTIMO_ROTEIRO["nome_roteiro"],
            data_fim_str=ULTIMO_ROTEIRO["data_fim"],
        )
    except Exception as e:
        return jsonify({"erro": f"Erro ao gerar o Excel: {e}"}), 500
    return send_file(
        str(output_path),
        as_attachment=True,
        download_name=output_path.name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _formatar_data_entrega(iso_str):
    if not iso_str:
        return ""
    from datetime import datetime
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "")).strftime("%d/%m/%Y")
    except ValueError:
        return iso_str


PAGINA_HTML = """
<!doctype html>
<html lang="pt-br">
<head>
<meta charset="utf-8">
<title>Roteirista de PCP — Kit Lanche Express</title>
<link rel="icon" type="image/png" href="data:image/png;base64,__FAVICON_KLE_B64__">
<style>
  :root {
    color-scheme: light;
    --verde: #2c7019;
    --verde-escuro: #1f5211;
    --verde-claro: #e8f3e3;
    --vermelho: #e02612;
    --vermelho-escuro: #b31d0d;
    --vermelho-claro: #fdeceb;
  }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif;
    margin: 0; padding: 24px; background: #f6f7f4; color: #1a1a1a;
  }
  h1 { font-size: 20px; margin: 0; color: var(--verde-escuro); }
  h2 {
    font-size: 15px; margin: 28px 0 10px; padding-left: 10px;
    border-left: 4px solid var(--verde); color: #1a1a1a;
  }
  h3 { font-size: 13px; margin: 0 0 8px; color: var(--verde-escuro); }
  .cabecalho {
    display: flex; align-items: center; gap: 16px; background: #fff;
    padding: 14px 20px; border-radius: 10px; border: 1px solid #e2e4e8;
    border-top: 4px solid var(--vermelho); margin-bottom: 20px;
  }
  .cabecalho img { height: 46px; width: auto; display: block; }
  .cabecalho .titulos { display: flex; flex-direction: column; }
  .cabecalho .subtitulo { font-size: 12px; color: #666; margin-top: 2px; }
  .picking-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 20px;
  }
  .barra {
    display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
    background: #fff; padding: 14px 16px; border-radius: 10px;
    border: 1px solid #e2e4e8; border-top: 3px solid var(--verde); margin-bottom: 20px;
  }
  .barra label { font-size: 13px; color: #444; }
  .barra input[type=text] {
    padding: 8px 10px; border: 1px solid #cbd0d8; border-radius: 6px; font-size: 14px; width: 130px;
  }
  .barra input[type=text]:focus { outline: none; border-color: var(--verde); }
  .barra input#roteiro { width: 160px; }
  button {
    padding: 8px 14px; border-radius: 6px; border: 1px solid #cbd0d8;
    background: #fff; cursor: pointer; font-size: 14px; font-weight: 600;
  }
  button.primario { background: var(--verde); color: #fff; border-color: var(--verde); }
  button.primario:hover:not(:disabled) { background: var(--verde-escuro); border-color: var(--verde-escuro); }
  button.excel { background: var(--vermelho); color: #fff; border-color: var(--vermelho); }
  button.excel:hover:not(:disabled) { background: var(--vermelho-escuro); border-color: var(--vermelho-escuro); }
  button:disabled { opacity: 0.5; cursor: default; }
  #status { font-size: 13px; color: #555; }
  #erro { color: var(--vermelho-escuro); font-size: 13px; margin-top: 8px; width: 100%; }
  .resultado { display: none; }
  .cards {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 12px; margin-bottom: 8px;
  }
  .card {
    background: #fff; border: 1px solid #e2e4e8; border-top: 3px solid var(--verde);
    border-radius: 10px; padding: 14px 16px;
  }
  .card .valor { font-size: 24px; font-weight: 700; color: var(--verde-escuro); }
  .card .rotulo { font-size: 12px; color: #666; margin-top: 2px; }
  .card.alerta { border-top-color: var(--vermelho); background: var(--vermelho-claro); }
  .card.alerta .valor { color: var(--vermelho-escuro); }
  .aviso {
    font-size: 13px; color: #7a5b00; background: #fff8e6; border: 1px solid #f0dca0;
    border-left: 4px solid var(--vermelho); border-radius: 8px; padding: 10px 12px; margin-bottom: 16px;
  }
  table {
    width: 100%; border-collapse: collapse; background: #fff;
    border: 1px solid #e2e4e8; border-radius: 10px; overflow: hidden; font-size: 13px;
  }
  th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid #eef0f3; }
  th { background: var(--verde-claro); font-weight: 700; color: var(--verde-escuro); }
  tr:last-child td { border-bottom: none; }
  td.num, th.num { text-align: right; }
  tr.revisar { background: #fff8e6; }
  tr.sem-lanche { background: #f2f7ff; }
  tr.total-row td { font-weight: 700; background: var(--verde-claro); border-top: 2px solid var(--verde); border-bottom: none; }
  .obs-revisar { color: #9a7300; font-weight: 600; }
  .obs-sem-lanche { color: #2a5db0; }
  .tabela-wrap { overflow-x: auto; }
  .vazio { font-size: 13px; color: #777; padding: 10px 0; }
</style>
</head>
<body>
  <div class="cabecalho">
    <img src="data:image/png;base64,__LOGO_KLE_B64__" alt="Kit Lanche Express">
    <div class="titulos">
      <h1>Roteirista de PCP</h1>
      <span class="subtitulo">Maxiprod — roteiro de cozinha, montagem e picking por período</span>
    </div>
  </div>

  <div class="barra">
    <label for="inicio">Data início:</label>
    <input type="date" id="inicio">
    <label for="fim">Data fim:</label>
    <input type="date" id="fim">
    <label for="roteiro">Nome do roteiro:</label>
    <input type="text" id="roteiro" placeholder="Roteiro 1" value="Roteiro 1">
    <button class="primario" id="btnGerar">Gerar roteiro</button>
    <button class="excel" id="btnExcel" disabled>Baixar Excel</button>
    <span id="status"></span>
    <div id="erro"></div>
  </div>

  <div class="resultado" id="resultado">
    <div class="cards" id="cards"></div>
    <div id="avisoIgnorados"></div>
    <div id="avisoSemProducao"></div>

    <h2>Roteiro de Cozinha (lanches a produzir, agrupados por pão)</h2>
    <div class="tabela-wrap"><table id="tabelaCozinha"><thead>
      <tr><th>Pão</th><th>Item</th><th class="num">Quantidade</th></tr>
    </thead><tbody></tbody></table></div>

    <h2>Roteiro de Montagem — Kits (por pedido)</h2>
    <div class="tabela-wrap"><table id="tabelaKits"><thead>
      <tr><th>Pedido</th><th>Cliente</th><th>Data Entrega</th><th>Código</th><th>Kit</th><th class="num">Quantidade</th><th>Observação</th><th>Início</th><th>Término</th></tr>
    </thead><tbody></tbody></table></div>

    <h2>Outros Itens (embalagem/combo)</h2>
    <div class="tabela-wrap"><table id="tabelaOutros"><thead>
      <tr><th>Pedido</th><th>Cliente</th><th>Item</th><th class="num">Quantidade</th></tr>
    </thead><tbody></tbody></table></div>

    <h2>Picking do Período</h2>
    <div class="picking-grid">
      <div>
        <h3>Pães</h3>
        <div class="tabela-wrap"><table id="tabelaPickingPaes"><thead>
          <tr><th>Modelo</th><th class="num">Quantidade</th></tr>
        </thead><tbody></tbody></table></div>
      </div>
      <div>
        <h3>Frios / Recheios</h3>
        <div class="tabela-wrap"><table id="tabelaPickingFrios"><thead>
          <tr><th>Item</th><th class="num">Fatias</th><th class="num">Peso (kg)</th><th class="num">Peças p/ picking</th></tr>
        </thead><tbody></tbody></table></div>
      </div>
      <div>
        <h3>Secos (complementos)</h3>
        <div class="tabela-wrap"><table id="tabelaPickingSecos"><thead>
          <tr><th>Item</th><th class="num">Quantidade</th></tr>
        </thead><tbody></tbody></table></div>
      </div>
      <div>
        <h3>Sucos</h3>
        <div class="tabela-wrap"><table id="tabelaPickingSucos"><thead>
          <tr><th>Item</th><th class="num">Quantidade</th></tr>
        </thead><tbody></tbody></table></div>
      </div>
      <div>
        <h3>Frutas</h3>
        <div class="tabela-wrap"><table id="tabelaPickingFrutas"><thead>
          <tr><th>Item</th><th class="num">Quantidade</th></tr>
        </thead><tbody></tbody></table></div>
      </div>
    </div>
    <div class="aviso">Secos, sucos e frutas só contam os kits com composição confirmada (sem "Revisar") — dá pra faltar item de kit que caiu no fallback por nome.</div>
  </div>

<script>
// Input type="date" mostra um mini calendário nativo do navegador, mas
// trabalha com valor no formato ISO (AAAA-MM-DD) -- o backend continua
// esperando DD/MM/AAAA (mesmo formato de sempre, usado também no Excel),
// então converte só na hora de montar a chamada pra API (14/09/2026).
function hojeISO() {
  const d = new Date();
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  return `${d.getFullYear()}-${mm}-${dd}`;
}
function isoParaBr(iso) {
  if (!iso) return '';
  const [ano, mes, dia] = iso.split('-');
  return `${dia}/${mes}/${ano}`;
}
document.getElementById('inicio').value = hojeISO();

function setStatus(msg) { document.getElementById('status').textContent = msg || ''; }
function setErro(msg) { document.getElementById('erro').textContent = msg || ''; }
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function gerar() {
  const inicio = isoParaBr(document.getElementById('inicio').value.trim());
  const fim = isoParaBr(document.getElementById('fim').value.trim());
  const roteiro = document.getElementById('roteiro').value.trim() || 'Roteiro 1';
  setErro('');
  if (!inicio) { setErro('Informe a data de início.'); return; }

  setStatus('Buscando pedidos no Maxiprod e montando o roteiro...');
  document.getElementById('btnGerar').disabled = true;
  document.getElementById('btnExcel').disabled = true;
  document.getElementById('resultado').style.display = 'none';

  try {
    const params = new URLSearchParams({ inicio, roteiro });
    if (fim) params.set('fim', fim);
    const resp = await fetch(`/api/gerar?${params.toString()}`);
    const json = await resp.json();
    if (!resp.ok) { setErro(json.erro || 'Erro desconhecido.'); setStatus(''); return; }

    renderizar(json);
    setStatus('');
    document.getElementById('btnExcel').disabled = false;
  } catch (e) {
    setErro('Erro de conexão com o dashboard: ' + e);
    setStatus('');
  } finally {
    document.getElementById('btnGerar').disabled = false;
  }
}

function renderizar(json) {
  document.getElementById('resultado').style.display = 'block';

  const cards = document.getElementById('cards');
  const item = (valor, rotulo, alerta) => `
    <div class="card${alerta ? ' alerta' : ''}">
      <div class="valor">${valor}</div>
      <div class="rotulo">${rotulo}</div>
    </div>`;
  cards.innerHTML = [
    item(json.total_pedidos, 'Pedidos aprovados no período'),
    item(json.total_lanches, 'Total de lanches a produzir'),
    item(json.total_kits, 'Total de kits a montar'),
    item(json.qtd_kits_sem_lanche, 'Kits sem lanche (só complementos)', json.qtd_kits_sem_lanche > 0),
    item(json.qtd_kits_revisar, 'Kits pra revisar (composição não confirmada)', json.qtd_kits_revisar > 0),
  ].join('');

  const avisoIgnoradosDiv = document.getElementById('avisoIgnorados');
  if (json.pedidos_ignorados_estado && json.pedidos_ignorados_estado.length) {
    const lista = json.pedidos_ignorados_estado
      .map(p => escapeHtml(`Pedido ${p.numero} — ${p.cliente} (${p.estado})`))
      .join(', ');
    avisoIgnoradosDiv.innerHTML = `<div class="aviso">${json.pedidos_ignorados_estado.length} pedido(s) no período NÃO entraram no roteiro por não estarem aprovados: ${lista}</div>`;
  } else {
    avisoIgnoradosDiv.innerHTML = '';
  }

  const avisoDiv = document.getElementById('avisoSemProducao');
  if (json.pedidos_sem_producao && json.pedidos_sem_producao.length) {
    avisoDiv.innerHTML = `<div class="aviso">${json.pedidos_sem_producao.length} pedido(s) sem item de lanche/kit (só embalagem/outros): ${json.pedidos_sem_producao.map(escapeHtml).join(', ')}</div>`;
  } else {
    avisoDiv.innerHTML = '';
  }

  const corpoCozinha = document.querySelector('#tabelaCozinha tbody');
  corpoCozinha.innerHTML = json.cozinha.length
    ? json.cozinha.map((c, i) => {
        // Só repete o nome do pão na primeira linha do grupo -- deixa visualmente
        // agrupado (Simples/Simples/Simples, Integral/Integral, ...) sem poluir.
        const mesmoPaoDaAnterior = i > 0 && json.cozinha[i - 1].pao === c.pao;
        const classe = c.pao === 'Revisar' ? 'revisar' : '';
        return `<tr class="${classe}">
          <td>${mesmoPaoDaAnterior ? '' : `<b>${escapeHtml(c.pao)}</b>`}</td>
          <td>${escapeHtml(c.item)}</td>
          <td class="num">${c.quantidade}</td>
        </tr>`;
      }).join('') + `<tr class="total-row"><td colspan="2">TOTAL</td><td class="num">${json.total_lanches}</td></tr>`
    : '<tr><td colspan="3" class="vazio">Nenhum lanche no período.</td></tr>';

  const corpoKits = document.querySelector('#tabelaKits tbody');
  corpoKits.innerHTML = json.montagem_kits.length
    ? json.montagem_kits.map(k => {
        let obs = '';
        if (k.revisar) obs += '<span class="obs-revisar">Revisar (composição não confirmada)</span>';
        if (k.sem_lanche) obs += (obs ? ' / ' : '') + '<span class="obs-sem-lanche">Sem lanche (só complementos)</span>';
        const classe = k.revisar ? 'revisar' : (k.sem_lanche ? 'sem-lanche' : '');
        return `<tr class="${classe}">
          <td>${escapeHtml(k.numero)}</td>
          <td>${escapeHtml(k.cliente)}</td>
          <td>${escapeHtml(k.entrega_data_fmt)}</td>
          <td>${k.codigo_kit ? escapeHtml(k.codigo_kit) : ''}</td>
          <td>${escapeHtml(k.kit)}</td>
          <td class="num">${k.quantidade}</td>
          <td>${obs}</td>
          <td></td>
          <td></td>
        </tr>`;
      }).join('') + `<tr class="total-row"><td colspan="5">TOTAL</td><td class="num">${json.total_kits}</td><td></td><td></td><td></td></tr>`
    : '<tr><td colspan="9" class="vazio">Nenhum kit no período.</td></tr>';

  const corpoOutros = document.querySelector('#tabelaOutros tbody');
  corpoOutros.innerHTML = json.montagem_outros.length
    ? json.montagem_outros.map(o => `<tr>
        <td>${escapeHtml(o.numero)}</td>
        <td>${escapeHtml(o.cliente)}</td>
        <td>${escapeHtml(o.item)}</td>
        <td class="num">${o.quantidade}</td>
      </tr>`).join('')
    : '<tr><td colspan="4" class="vazio">Nenhum item nesta categoria.</td></tr>';

  const picking = json.picking || {};

  const corpoPaes = document.querySelector('#tabelaPickingPaes tbody');
  corpoPaes.innerHTML = (picking.paes && picking.paes.length)
    ? picking.paes.map(p => `<tr class="${p.item === 'Revisar' ? 'revisar' : ''}">
        <td>${escapeHtml(p.item)}</td><td class="num">${p.quantidade}</td>
      </tr>`).join('')
    : '<tr><td colspan="2" class="vazio">Sem pão no período.</td></tr>';

  const corpoFrios = document.querySelector('#tabelaPickingFrios tbody');
  corpoFrios.innerHTML = (picking.frios && picking.frios.length)
    ? picking.frios.map(f => `<tr>
        <td>${escapeHtml(f.item)}</td>
        <td class="num">${f.fatias}</td>
        <td class="num">${f.peso_total_kg}</td>
        <td class="num">${f.pecas_picking ?? '—'}</td>
      </tr>`).join('')
    : '<tr><td colspan="4" class="vazio">Sem frios no período.</td></tr>';

  const corpoSecos = document.querySelector('#tabelaPickingSecos tbody');
  corpoSecos.innerHTML = (picking.secos && picking.secos.length)
    ? picking.secos.map(s => `<tr><td>${escapeHtml(s.item)}</td><td class="num">${s.quantidade}</td></tr>`).join('')
    : '<tr><td colspan="2" class="vazio">Nenhum complemento seco confirmado no período.</td></tr>';

  const corpoSucos = document.querySelector('#tabelaPickingSucos tbody');
  corpoSucos.innerHTML = (picking.sucos && picking.sucos.length)
    ? picking.sucos.map(s => `<tr><td>${escapeHtml(s.item)}</td><td class="num">${s.quantidade}</td></tr>`).join('')
    : '<tr><td colspan="2" class="vazio">Nenhum suco confirmado no período.</td></tr>';

  const corpoFrutas = document.querySelector('#tabelaPickingFrutas tbody');
  corpoFrutas.innerHTML = (picking.frutas && picking.frutas.length)
    ? picking.frutas.map(s => `<tr><td>${escapeHtml(s.item)}</td><td class="num">${s.quantidade}</td></tr>`).join('')
    : '<tr><td colspan="2" class="vazio">Nenhuma fruta confirmada no período.</td></tr>';
}

function baixarExcel() {
  window.location.href = '/api/excel';
}

document.getElementById('btnGerar').addEventListener('click', gerar);
document.getElementById('btnExcel').addEventListener('click', baixarExcel);
document.getElementById('fim').addEventListener('keydown', (e) => { if (e.key === 'Enter') gerar(); });
document.getElementById('inicio').addEventListener('keydown', (e) => { if (e.key === 'Enter') gerar(); });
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
# nao roda mais sozinho com "python dashboard_pcp.py" (isso era so no
# dashboard.py original, standalone, no PC local).
