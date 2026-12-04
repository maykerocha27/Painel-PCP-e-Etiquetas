"""Cliente GraphQL para a API do Maxiprod.

Copia exata do maxiprod_client.py do Projeto Etiqueta -- mesma autenticacao
e mesma query ja validadas la (token puro no header Authorization, sem
"Bearer"). Mantido como arquivo separado aqui pra este projeto ficar
autocontido (nao depender de outra pasta pra rodar).
"""
import requests
from . import config


class MaxiprodClient:
    def __init__(self, api_url=None, token=None):
        self.api_url = api_url or config.MAXIPROD_API_URL
        self.token = token or config.MAXIPROD_API_TOKEN
        if not self.token:
            raise ValueError(
                "Token do Maxiprod ausente. Preencha MAXIPROD_API_TOKEN no arquivo .env."
            )

    def _headers(self):
        # IMPORTANTE: o Maxiprod NAO usa "Authorization: Bearer <token>" (da
        # erro "token invalido") nem le um header "x-api-key" separado (da
        # erro "token nulo/vazio"). O que funciona: token puro direto no
        # header Authorization.
        return {
            "Authorization": self.token,
            "Content-Type": "application/json",
        }

    def query(self, query: str, variables: dict = None):
        resp = requests.post(
            self.api_url,
            json={"query": query, "variables": variables or {}},
            headers=self._headers(),
            timeout=30,
        )
        if not resp.ok:
            print(f"\n--- Resposta de erro do Maxiprod (status {resp.status_code}) ---")
            print(resp.text[:3000])
            print("--- fim da resposta ---\n")
        resp.raise_for_status()
        data = resp.json()
        if "errors" in data:
            raise RuntimeError(f"Erro na API do Maxiprod: {data['errors']}")
        return data["data"]

    # Mesma query do Projeto Etiqueta -- ja traz tudo que precisamos:
    # numero do pedido, cliente, data de entrega e os itens (descricao +
    # quantidade). Filtro por data de entrega usa a convencao HotChocolate
    # (gte/lt), entao o intervalo e sempre [inicio do dia, inicio do dia
    # seguinte).
    PEDIDOS_POR_ENTREGA_QUERY = """
    query PedidosPorEntrega($inicio: LocalDate!, $fim: LocalDate!, $skip: Int, $take: Int) {
      pedidosDeVenda(
        skip: $skip
        take: $take
        where: { entregaData: { gte: $inicio, lt: $fim } }
      ) {
        totalCount
        items {
          id
          numero
          emissaoData
          entregaData
          volumesQuantidade
          estado
          cliente {
            nomeFantasia
            razaoSocial
          }
          itensDoPedidoDeVenda {
            itemId
            descricao
            quantidade
          }
        }
      }
    }
    """

    def buscar_pedidos_por_data_entrega(self, inicio_iso: str, fim_iso: str, skip: int = 0, take: int = 200):
        """Busca pedidos com entregaData no intervalo [inicio, fim)."""
        variables = {"inicio": inicio_iso, "fim": fim_iso, "skip": skip, "take": take}
        data = self.query(self.PEDIDOS_POR_ENTREGA_QUERY, variables)
        return data["pedidosDeVenda"]

    def buscar_todos_pedidos_por_data_entrega(self, inicio_iso: str, fim_iso: str, take: int = 200):
        """Igual ao acima, mas pagina automaticamente ate trazer todos os
        pedidos do intervalo (usa totalCount pra saber quando parar)."""
        todos = []
        skip = 0
        total = None
        while total is None or skip < total:
            resultado = self.buscar_pedidos_por_data_entrega(inicio_iso, fim_iso, skip=skip, take=take)
            total = resultado["totalCount"]
            itens = resultado["items"]
            todos.extend(itens)
            if not itens:
                break
            skip += take
        return todos, (total or 0)

    # --- Estrutura do produto (ficha tecnica / BOM) ---
    # Descoberto via schema_maxiprod.json em 08/09/2026: cada produto e um
    # "ItemOuGrupo", e sua composicao (o que ele "contem") fica na query raiz
    # "itensOuGruposDaEstruturaDoProduto", filtrando por itemOuGrupoPaiId = id
    # do produto pai (o kit). Os filhos tem "codigo" com prefixo MONT/BEB/COM/
    # FRU/EMB indicando o tipo (lanche montado / bebida / complemento seco /
    # fruta / embalagem) -- usamos isso pra achar o(s) lanche(s) de verdade
    # dentro de cada kit, em vez de tentar adivinhar pelo texto da descricao
    # do kit (que pode ser generico/repetido, tipo "Personalizado").
    ESTRUTURA_PRODUTO_QUERY = """
    query EstruturaProdutos($ids: [Long!], $skip: Int, $take: Int) {
      itensOuGruposDaEstruturaDoProduto(
        skip: $skip
        take: $take
        where: { itemOuGrupoPaiId: { in: $ids } }
      ) {
        totalCount
        items {
          itemOuGrupoPaiId
          quantidadeLiquida
          itemOuGrupoFilho {
            id
            codigo
            descricao
          }
        }
      }
    }
    """

    # --- Codigo proprio de um item (nao dos filhos) ---
    # Descoberto em 11/09/2026 (pedido 5333, Federacao Paulista de Futebol):
    # existem itens vendidos AVULSOS (sem kit por cima) cuja DESCRICAO no
    # pedido e o nome comercial/institucional do produto (ex: "Baguete
    # Simples com Presunto e Mussarela", "Banana") em vez de vir com o
    # prefixo "MONT"/"FRU" no texto -- entao classificar_item() classifica
    # como "outro" (texto nao comeca com KIT/MONT), e como esses itens sao
    # produtos ATOMICOS (sem filhos/estrutura, pois nao embrulham nada), a
    # busca de composicao (buscar_estrutura_produtos) nao acha nada e o item
    # cai em "outros itens" igual embalagem -- mesmo sendo, na verdade, um
    # lanche/fruta de verdade. Pra pegar esse caso precisamos do CODIGO
    # PROPRIO do item (nao dos filhos dele), que fica na query raiz "itens".
    ITENS_POR_ID_QUERY = """
    query ItensPorId($ids: [Long!], $skip: Int, $take: Int) {
      itens(skip: $skip, take: $take, where: { id: { in: $ids } }) {
        totalCount
        items { id codigo descricao }
      }
    }
    """

    def buscar_itens_por_id(self, item_ids: list, take: int = 500):
        """Busca o codigo/descricao cadastrados do PROPRIO item (nao da
        composicao/filhos dele), pelos ids. Devolve dict {id: {"codigo":...,
        "descricao":...}}. Ids nao encontrados simplesmente nao aparecem."""
        ids_unicos = sorted({i for i in item_ids if i is not None})
        if not ids_unicos:
            return {}

        resultado = {}
        skip = 0
        total = None
        while total is None or skip < total:
            data = self.query(self.ITENS_POR_ID_QUERY, {"ids": ids_unicos, "skip": skip, "take": take})
            bloco = data["itens"]
            total = bloco["totalCount"]
            for item in bloco["items"]:
                resultado[item["id"]] = {
                    "codigo": item.get("codigo") or "",
                    "descricao": item.get("descricao"),
                }
            if not bloco["items"]:
                break
            skip += take
        return resultado

    def buscar_estrutura_produtos(self, item_ids: list, take: int = 500):
        """Busca a composicao (itens filhos) de varios produtos de uma vez,
        pelos ids dos produtos pai (kits). Devolve um dict:
            {item_pai_id: [{"descricao":..., "codigo":..., "quantidade_liquida":...}, ...]}
        Ids sem nenhum filho cadastrado simplesmente nao aparecem no dict.
        """
        ids_unicos = sorted({i for i in item_ids if i is not None})
        if not ids_unicos:
            return {}

        resultado = {}
        skip = 0
        total = None
        while total is None or skip < total:
            data = self.query(self.ESTRUTURA_PRODUTO_QUERY, {"ids": ids_unicos, "skip": skip, "take": take})
            bloco = data["itensOuGruposDaEstruturaDoProduto"]
            total = bloco["totalCount"]
            for item in bloco["items"]:
                pai_id = item["itemOuGrupoPaiId"]
                filho = item.get("itemOuGrupoFilho") or {}
                resultado.setdefault(pai_id, []).append({
                    "descricao": filho.get("descricao"),
                    "codigo": filho.get("codigo") or "",
                    "quantidade_liquida": item.get("quantidadeLiquida") or 0,
                })
            if not bloco["items"]:
                break
            skip += take
        return resultado
