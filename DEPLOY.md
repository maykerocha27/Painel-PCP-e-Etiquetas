# Painéis KLE (PCP + Etiquetas) — um repositório só, um serviço só

Esta pasta junta os dois painéis num único site, com um menu lateral
esquerdo fixo ("Painel PCP" / "Etiquetas") pra trocar entre eles. Um
repositório no GitHub, um serviço no Render, uma URL só pro supervisor.

Os dashboards originais nos PCs (Projeto Roteiro PCP e Projeto Etiqueta,
rodando com `python dashboard.py` localmente) **não mudam em nada** —
isso aqui é uma cópia separada, só pra hospedagem.

## 1. Criar o repositório no GitHub

1. github.com → **New repository** → nome (ex: `paineis-kle`) → **Private** → Create.
2. **Add file → Upload files** → arraste TODOS os arquivos e pastas desta pasta (`app.py`, `requirements.txt`, `pcp/`, `etiquetas/`, etc.) → desça até o fim → **Commit changes**.
   - O GitHub aceita arrastar pastas inteiras (`pcp/` e `etiquetas/` com tudo dentro) de uma vez.

## 2. Criar o serviço no Render

1. render.com → conta grátis (sem cartão) → **New** → **Web Service** → conecte o repositório criado acima.
2. Preencha:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:app --bind 0.0.0.0:$PORT`
   - **Instance Type**: Free
3. Em **Environment Variables**, adicione:
   - `MAXIPROD_API_TOKEN` = (o mesmo token usado nos dois projetos no PC do Mayke)
   - `PRINTER_NAME` = `nao-usado-nuvem` (qualquer texto — só pra não travar a validação de config; essa versão não imprime de verdade)
   - `PAINEL_SENHA` = (uma senha à sua escolha — protege os DOIS painéis)
   - `PAINEL_USUARIO` = (opcional, padrão `kle`)
4. **Create Web Service**. Primeiro deploy demora alguns minutos.
5. A URL final (ex: `https://paineis-kle.onrender.com`) já abre direto no Painel PCP (`/pcp`), com o botão "Etiquetas" no menu da esquerda pra trocar.

## O que funciona e o que não

- **Painel PCP** (`/pcp`): roteiro de cozinha + montagem funcionam 100%. O botão **"Baixar Excel"** não funciona nessa versão hospedada (depende de um arquivo que só existe no OneDrive local do PC) — mostra erro em vez de travar.
- **Etiquetas** (`/etiquetas`): buscar pedidos, ver preview e baixar PDF funcionam normal. O botão **Imprimir** / **Imprimir todas** mostra um aviso — a impressão física de verdade continua só no PC do Mayke, que tem a impressora USB conectada.
- Plano gratuito do Render: dorme depois de 15 min sem acesso, primeiro acesso do dia demora ~1 min pra acordar (vale pros dois painéis juntos, já que é um serviço só).

## Pra atualizar depois de uma mudança no código

Repete o passo 1.2 (Upload files, sobrescrevendo os arquivos que mudaram)
no mesmo repositório — o Render redeploya sozinho assim que detecta o
commit novo.
