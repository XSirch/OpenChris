# OpenChris

Painel pessoal da carteira de investimentos, para consultar pelo celular ou pelo computador. Os dados vêm da Pluggy (Open Finance) uma vez por dia, as cotações da bolsa vêm do Yahoo Finance durante o pregão, e o que a Pluggy não informa (metas, preços médios, carteira-alvo de ações) fica num arquivo JSON mantido à mão.

O painel é um site em Python (Flask), sem banco de dados, protegido por senha, com cinco abas. O OpenChris só mostra e calcula: não envia ordens à corretora nem movimenta dinheiro.

## As abas

### Visão geral (`/`)

- Patrimônio total e a variação desde a atualização anterior.
- Composição do patrimônio, evolução diária (um ponto por atualização) e divisão por instituição.
- **Alocação e metas AUVP:** cada classe do Diagrama do Cerrado comparada com a meta, sem a reserva de emergência. Mostra quanto falta ou sobra em cada classe.
- **Renda fixa:** divisão por indexador (pós, IPCA+, prefixado) contra as metas de indexador.
- **Aporte do mês:** divide um valor pela carteira inteira. Primeiro completa a reserva de emergência; o resto vai para as classes mais abaixo da meta, sem vender nada (a que mais falta recebe primeiro, até ficar tão perto da meta quanto a seguinte). A parte da renda fixa sai dividida por indexador, e a de Ações Nacionais vira as compras da aba Ações. Classes em `aporte.fora` não recebem.
- **Avisos:** entre eles, compras e vendas que a Pluggy trouxe com o preço de fechamento, a confirmar pelo extrato de negociação da B3.
- **Reserva de emergência:** quanto já existe contra o valor-alvo.
- **Marcação a mercado:** valor de hoje contra o valor esperado desde o aporte, todos os dias, para títulos com taxa contratada (Tesouro Direto, debêntures, CRI e CRA) e para fundos e ETFs de renda fixa, estes contra o CDI. Avisa quando o rendimento passa 20% do esperado, com pelo menos 30 dias de aplicação e ganho extra de 1% do aplicado (`marcacao` em `carteira.json`: `limite`, `dias_minimos`, `ganho_minimo`). CDB, LCI e LCA ficam fora, porque o banco informa o saldo pela curva. Os índices vêm do Banco Central (séries 11, 12 e 433). O app Android notifica uma vez por oportunidade.

### Posições (`/posicoes`)

- Mapa da renda variável (área pelo valor, cor pela rentabilidade) e lucro ou prejuízo por ativo.
- Tabelas da renda variável e da renda fixa, com quantidade, valor, rentabilidade e a nota AUVP de cada ativo.
- Vencimentos da renda fixa nos próximos 12 meses e concentração por emissor contra o limite do FGC.

### Movimento (`/movimento`)

- Consumo por mês nos últimos 12 meses e as maiores categorias de gasto.
- Aplicações e resgates, proventos recebidos e saldo de contas e cartões.
- Lançamentos dos últimos 60 dias, com filtro por texto.

### Imposto (`/imposto`)

- **Vendas:** entram sozinhas quando a Pluggy mostra a posição diminuindo, com o preço de fechamento como estimativa e o preço médio do livro de compras. O preço é confirmado pelo extrato de negociação da B3 com `tools/corrigir_operacao.py`; **Remover** tira uma venda errada.
- **Mês a mês:** vendas, lucro ou prejuízo, prejuízo acumulado a compensar e imposto devido, separados em ações, day trade e FIIs. Vendas de ações até R$ 20 mil no mês ficam isentas.
- **Relatório do ano** (`/imposto/ano`): o quadro de renda variável mês a mês, os DARFs, as vendas do ano e os Bens e Direitos em 31/12, com o texto de discriminação pronto para a declaração. Dá para imprimir, salvar em PDF ou baixar em planilha (`/imposto/ano.csv`).

### Ações (`/acoes`)

A carteira-alvo de ações: a lista do bloco `acoes` do JSON. O peso de cada ação é proporcional à nota dela no Diagrama do Cerrado (`notas_auvp`): nota zero ou negativa dá peso zero, e ação sem nota fica com a média das notas conhecidas, com um aviso, até a nota ser preenchida. Se o bloco tiver `pesos`, valem esses pesos fixos e a nota fica só para consulta. O índice a bater (`referencia`, o AUVP11) entra só na comparação. O endereço antigo, `/espelho`, redireciona para cá: a aba nasceu como uma cópia ("espelho") da carteira do índice do AUVP11 e virou uma lista própria de ações.

- **Aderência à carteira-alvo:** quanto a sua carteira de ações nacionais já se parece com a carteira-alvo, e uma frase com o que fazer no mês.
- **O que fazer agora:** informe o aporte do mês e clique em **Calcular**. O painel soma o aporte ao dinheiro das vendas liberadas e compra uma ação por vez na que está mais abaixo do peso. As ordens aparecem com o código do fracionário (final F) quando a quantidade não fecha lote de 100. **Copiar ordens** copia a lista para colar na corretora, e cada ordem pode ser marcada como feita.
- **Alvo × sua carteira:** o peso de cada ação hoje, considerando só o que você tem, contra o peso alvo (traço branco). As ações que você tem fora da carteira-alvo aparecem com alvo 0%. Em "Ver em tabela", a nota AUVP, os valores e quanto falta até o alvo.
- **Carteira-alvo × AUVP11 e outros índices:** rendimento acumulado, com dividendos, da carteira-alvo (simulada com cada ação comprada com o seu peso alvo no início do período), do AUVP11, do Ibovespa, do CDI e da poupança. Escolha o período (3M, 6M, 1A, Tudo) e marque, nas caixas de seleção, as séries a mostrar; o navegador guarda a escolha. Abaixo do gráfico, a tabela **Mês a mês** mostra o rendimento de cada mês das séries marcadas, a diferença entre a carteira-alvo e o AUVP11 e o total do período. Fontes: Yahoo Finance e Banco Central (séries 12 e 195), atualizadas a cada 12 horas.
- **Saindo da carteira:** o que está em ações nacionais e não faz parte da carteira-alvo. A venda é liberada quando a cotação chega ao seu preço médio, ou quando vence o prazo (`prazo_venda_meses`, contado de `ativado_em`); aí a venda com prejuízo abate o IR. Tickers em `vender` são vendas já decididas, que não esperam nem preço médio nem prazo. Vendas com lucro respeitam o teto de R$ 20 mil vendidos no mês.

### Comum a todas as abas

- **Atualizar** (no topo) busca os dados na Pluggy e as cotações na hora.
- O ícone de olho (ou a tecla H) oculta os valores em reais; a escolha fica guardada no navegador.
- Os avisos aparecem no topo: vendas liberadas, compras ainda não liquidadas, falhas de atualização.

## De onde vêm os dados

**Pluggy.** O servidor busca contas, investimentos e lançamentos **uma vez por dia, às 8h de Brasília**. Se estava parado nesse horário, busca ao iniciar. Se a busca falhar, tenta de novo a cada 30 minutos, até seis vezes no dia, e o painel continua mostrando os últimos dados válidos com um aviso. Cada atualização bem-sucedida grava um ponto em `historico.json`, usado no gráfico de evolução.

**Negociações.** A posição de uma corretora pode chegar com dias de atraso. O servidor lê também as compras e vendas de cada investimento e soma à posição as que ela ainda não reflete, com o preço e a data do pregão. Quando a quantidade da Pluggy muda, o ajuste sai sozinho. O que ela não lista entra por `compras_pendentes`, com `data` (AAAA-MM-DD) opcional.

**Últimos aportes.** A aba Movimento lista as compras e aplicações dos últimos 12 meses. Um débito de aplicação na conta sem compra correspondente aparece como "Ativo não identificado".

**Cotações.** Ações, FIIs e ETFs usam a cotação do Yahoo Finance (endpoint público, não oficial, com alguns minutos de atraso): a cada 5 minutos durante o pregão e a cada hora fora dele. Valor das posições, resultado e alocação são recalculados com esse preço, e a página recarrega sozinha a cada 5 minutos enquanto o pregão está aberto. Se a cotação de um ticker falhar, vale o preço de fechamento da Pluggy. Ações da carteira-alvo que você ainda não tem também são cotadas, para o cálculo das compras.

**Pasta de estado.** Tudo o que o servidor grava fica em `OPENCHRIS_STATE` (`/var/lib/openchris` no contêiner, `instance/` localmente): a última resposta da Pluggy, cotações, histórico, livro de preço médio, vendas registradas e o histórico do comparativo.

## Dados mantidos à mão

O repositório é público, então os dados reais da carteira nunca entram no Git. [openchris/carteira.json](openchris/carteira.json) é só um exemplo com o formato. O servidor procura os dados nesta ordem e usa o primeiro que encontrar:

1. `carteira.json` na pasta de estado, salvo pelo site ou por `tools/enviar_carteira.py`, sem novo deploy;
2. a variável de ambiente `OPENCHRIS_CARTEIRA`, com o JSON puro ou comprimido em gzip e codificado em base64. Serve de ponto de partida: só vale enquanto o servidor não tiver uma carteira salva;
3. `openchris/carteira.local.json`, ignorado pelo Git, para uso local;
4. o exemplo `openchris/carteira.json`.

Campos do arquivo:

| Campo | Para que serve |
|---|---|
| `metas`, `rf_indexadores` | Metas da AUVP por classe e por indexador da renda fixa. |
| `reserva` | Valor-alvo da reserva de emergência e trechos de nome que marcam um ativo como reserva. |
| `classe_por_ticker`, `rf_indexador_por_ticker` | Classe de cada ETF ou fundo pelo que ele investe, e indexador de ETFs de renda fixa. |
| `categorias_internas` | Categorias de lançamento que são transferências entre contas e não contam como gasto. |
| `precos_medios` | Preço médio inicial por ticker e instituição. Depois, o livro de compras e vendas mantém o preço médio sozinho. |
| `compras_pendentes` | Compras ainda não liquidadas. O painel avisa quando a Pluggy já mostra a quantidade nova e deixa de usar a pendência. |
| `posicoes_manuais` | Posições fora da Pluggy, como a previdência. |
| `notas_auvp`, `notas_auvp_data` | Notas dos ativos no Diagrama do Cerrado e a data da consulta. |
| `acoes` | A carteira-alvo da aba Ações: `ativos` (lista de tickers; o peso vem de `notas_auvp`), `pesos` (opcional: peso fixo de cada ação em %, somando 100, no lugar da nota), `vender` (vendas decididas), `referencia` (índice a bater), `prazo_venda_meses`, `ativado_em` e `corretora`. |
| `aporte` | `fora`: classes que não recebem aporte novo (por exemplo `["Fundos Imobiliários"]`). |
| `ir` | Prejuízo de anos anteriores a compensar (`prejuizo_anterior`, `prejuizo_anterior_ate`) e vendas antigas (`vendas`). |

A planilha gerada por `C:\Fin\pluggy_sync.py` (`carteira_pluggy.xlsx`) tem a própria cópia das metas: ao mudar uma meta, mude nos dois lugares.

**Para mudar a carteira sem deploy:**

- **Pelo site:** Ações → *editar* (`/acoes/carteira`). Uma ação por linha com a nota AUVP (`ITUB4 11`) e, se quiser pesos fixos, a porcentagem em todas as linhas (`ITUB4 11 15%`), e as vendas decididas. Ticker novo é conferido na cotação da B3. Salvar grava `carteira.json` na pasta de estado e vale na hora, no site e no app. Cada versão anterior fica em `carteira-versoes/` (as 30 últimas) e o botão *Voltar para a versão anterior* desfaz.
- **Do computador:** edite `openchris/carteira.local.json` e rode `python tools/enviar_carteira.py --url https://seu-painel --ambiente caminho/do/arquivo.env`. O script lê o token do app (`OPENCHRIS_APP_TOKEN`) sem mostrá-lo, mostra o que muda e envia o arquivo inteiro. Se o site salvou algo depois da última mudança do arquivo local, ele não envia: use `--baixar` para trazer a carteira do servidor para o arquivo local, ou `--forcar` para sobrescrever.

A variável `OPENCHRIS_CARTEIRA` só precisa ser atualizada se o volume for recriado. Para gerar o valor dela:

```
python -c "import base64,gzip,json;print(base64.b64encode(gzip.compress(json.dumps(json.load(open('openchris/carteira.local.json',encoding='utf-8')),ensure_ascii=False,separators=(',',':')).encode())).decode())"
```

## Variáveis de ambiente

| Variável | Obrigatória | Para que serve |
|---|---|---|
| `OPENCHRIS_PASSWORD` | sim | Senha do site, com 12 caracteres ou mais. |
| `PLUGGY_CLIENT_ID`, `PLUGGY_CLIENT_SECRET` | para buscar dados | Credenciais da API da Pluggy: as de **Acesso à API** no [Pluggy Passport](https://passport.pluggy.ai/acesso-api), para uso pessoal, ou as de uma aplicação do Dashboard. |
| `PLUGGY_ITEM_IDS` | para buscar dados | IDs das conexões da Pluggy, separados por vírgula: o `itemId` de cada banco nessa mesma tela. Para trocar de acesso, rode antes `python tools/comparar_acesso.py ATUAL.env NOVO.env`, que compara os dois sem alterar nada. |
| `OPENCHRIS_CARTEIRA` | em produção | Os dados mantidos à mão (veja acima). |
| `OPENCHRIS_APP_TOKEN` | para a API | Token da API usada pelo app Android pessoal, com 32 caracteres ou mais. Vazio desliga a API. |
| `COOKIE_SECURE` | não | `1` (padrão) exige HTTPS no cookie de sessão; use `0` localmente. |
| `OPENCHRIS_STATE` | não | Pasta de estado. O contêiner já define `/var/lib/openchris`. |

## Publicação (EasyPanel)

O serviço `openchris` (projeto `app`) é um serviço Compose com fonte Git: este repositório, branch `main`, arquivo [compose.yaml](compose.yaml). No domínio HTTPS, o destino é o serviço **web** na porta **8000**. O volume `web-state` guarda a pasta de estado entre deploys.

**Deploy automático.** Um webhook do GitHub chama o gatilho de implantação do EasyPanel a cada push. Para publicar uma versão nova:

1. Faça o commit no branch de trabalho.
2. Rode `python tools/publicar.py "mensagem"`.

O script pega os arquivos do último commit, confere que não levam dados pessoais e cria com eles um commit no branch `main` do GitHub, sem o histórico local (que tem dados pessoais). Não faça push do branch de trabalho.

**Sem GitHub.** `python tools/export_compose.py` gera `dist/openchris/compose.yaml`, com o código e os dados de `carteira.local.json` embutidos. Cole o conteúdo num serviço Compose do tipo **Inline**. Esse arquivo fica fora do Git.

## Rodar e testar localmente

```
python -m pip install -r requirements.txt pytest
python -m openchris.vendor
python -m pytest -q -p no:asyncio tests
```

`python -m openchris.vendor` baixa o ECharts e a fonte Sora para `openchris/static/vendor`, conferindo o checksum. Para abrir no navegador, defina `OPENCHRIS_PASSWORD`, `COOKIE_SECURE=0` e as variáveis da Pluggy, e rode `python -m openchris`. O site responde em `http://127.0.0.1:8000`.

## API

Com `OPENCHRIS_APP_TOKEN` definido, o servidor liga as rotas abaixo, usadas por um app Android pessoal que fica fora deste repositório. Elas aceitam só `Authorization: Bearer <token>`; sem a variável, respondem 404.

| Rota | O que faz |
|---|---|
| `GET /api/painel` | O painel inteiro em JSON (com ETag). |
| `POST /api/atualizar` | Busca os dados na Pluggy e as cotações agora. |
| `GET /api/acoes?aporte=1000,00` | O plano da aba Ações para um aporte. |
| `GET /api/aporte?valor=1000,00` | A divisão de um aporte pela carteira inteira: reserva, classes, indexadores da renda fixa e compras de ações. |
| `POST /api/operacoes/<id>` | Corrige o preço (`preco`) e, se vier, a data (`data`, AAAA-MM-DD) de uma operação do livro de preço médio. |
| `POST /api/vendas/<id>/remover` | Remove uma venda da aba Imposto. |
| `GET /api/carteira` | A carteira em uso e de onde ela veio (servidor, variável ou arquivo). |
| `POST /api/carteira` | Substitui a carteira inteira pelo JSON enviado (usado por `tools/enviar_carteira.py`). |

Para corrigir uma operação estimada pelo extrato da B3: `python tools/corrigir_operacao.py --url https://seu-painel --ambiente caminho/do/arquivo.env` lista as operações (as de preço estimado marcadas), e `... ID PRECO AAAA-MM-DD` grava o preço e a data do pregão.

`/api/espelho` e o campo `espelho` do painel são os nomes antigos da aba Ações, mantidos para versões antigas do app.
