# OpenChris

O OpenChris é um painel pessoal para consultar a carteira de investimentos em poucos segundos, pelo celular ou pelo computador, e decidir o que fazer no mês. Ele mostra e calcula; as ordens são executadas pelo titular, na corretora.

## Escopo

- Patrimônio, alocação comparada às metas da AUVP, reserva de emergência, posições, contas, gastos e lançamentos recentes.
- Os números seguem as regras da planilha `carteira_pluggy.xlsx`: classes do Diagrama do Cerrado, reserva fora do diagrama e renda fixa dividida por indexador.
- Imposto de renda da renda variável: vendas, prejuízo a compensar, DARFs e o relatório do ano para a declaração.
- A carteira-alvo de ações: o que comprar com o aporte, o que vender e a comparação com o AUVP11, o Ibovespa, o CDI e a poupança.
- Os dados vêm da Pluggy uma vez por dia, às 8h de Brasília, e as cotações da bolsa durante o pregão. O que a Pluggy não informa fica no JSON da carteira, fora do repositório público.
- O acesso exige a senha do titular; o app Android usa um token.

## Fora do escopo

Classificação manual de gastos, documentos, agenda econômica, agentes e envio de ordens à corretora. As análises e as mudanças de meta são feitas na AUVP e refletidas no JSON da carteira.
