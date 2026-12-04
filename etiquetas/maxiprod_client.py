"""Cliente GraphQL para a API do Maxiprod."""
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
        # erro "token invalido") nem parece ler um header "x-api-key" separado
        # (da erro "token nulo/vazio"). Tentativa atual: token puro (sem
        # "Bearer ") direto no header Authorization.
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
            # Mostra o corpo da resposta antes de estourar o erro — o Maxiprod
            # costuma devolver 500 mesmo pra problemas de autenticacao (token
            # invalido/expirado), e o corpo geralmente tem a mensagem real.
            print(f"\n--- Resposta de erro do Maxiprod (status {resp.status_code}) ---")
            print(resp.text[:3000])
            print("--- fim da resposta ---\n")
        resp.raise_for_status()
        data = resp.json()
        if "errors" in data:
            raise RuntimeError(f"Erro na API do Maxiprod: {data['errors']}")
        return data["data"]

    # --- Introspection: usado por discover_schema.py para mapear os campos disponiveis ---
    INTROSPECTION_QUERY = """
    query IntrospectionQuery {
      __schema {
        queryType { name }
        types {
          name
          kind
          fields {
            name
            description
            args { name type { name kind ofType { name kind } } }
            type { name kind ofType { name kind ofType { name kind } } }
          }
        }
      }
    }
    """

    def discover_schema(self):
        return self.query(self.INTROSPECTION_QUERY)

    # Query confirmada via introspection real do schema do Maxiprod:
    # - pedidosDeVenda(skip, take, where, order) -> PedidosDeVendaCollectionSegment { items, totalCount }
    # - PedidoDeVenda.cliente -> Empresa { nomeFantasia, razaoSocial }
    # - Filtro por data de entrega usa PedidoDeVendaFilterInput.entregaData (gte/lt),
    #   seguindo a convencao padrao do HotChocolate (biblioteca GraphQL usada pelo Maxiprod).
    #
    # IMPORTANTE (descoberto em 25/08, corrigindo um bug anterior):
    # `volumesQuantidade` NAO e a quantidade de kits do pedido -- e a
    # quantidade de VOLUMES/CAIXAS que o proprio Maxiprod calcula (ex: 3).
    # A quantidade real de kits vem de somar `quantidade` dos itens em
    # `itensDoPedidoDeVenda` cuja `descricao` comeca com "KIT" (o pedido tem
    # outros itens tipo embalagem/combo que NAO devem entrar na soma).
    # ATUALIZADO em 08/10 (mesmo problema encontrado e corrigido no projeto
    # "Roteiro PCP"): o Maxiprod mudou o tipo esperado pelo filtro de
    # entregaData de DateTime pra LocalDate -- mandar um DateTime (com
    # horario/timezone) agora da erro 400 "is not compatible with the type
    # of the current location". Trocado pra LocalDate aqui tambem.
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
          cliente {
            nomeFantasia
            razaoSocial
          }
          itensDoPedidoDeVenda {
            descricao
            quantidade
          }
        }
      }
    }
    """

    def buscar_pedidos_por_data_entrega(self, inicio_iso: str, fim_iso: str, skip: int = 0, take: int = 200):
        """
        inicio_iso / fim_iso: datas simples no formato AAAA-MM-DD (ex: '2026-08-25),
        sem horario/timezone -- o scalar LocalDate do Maxiprod exige data pura
        (ver comentario acima de PEDIDOS_POR_ENTREGA_QUERY).
        Busca pedidos com entregaData no intervalo [inicio, fim).
        """
        variables = {"inicio": inicio_iso, "fim": fim_iso, "skip": skip, "take": take}
        data = self.query(self.PEDIDOS_POR_ENTREGA_QUERY, variables)
        return data["pedidosDeVenda"]
