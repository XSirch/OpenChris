import json
from datetime import date, datetime, timedelta

import pytest

from openchris import carteira, marcacao, pluggy
from openchris.web import create_app
from tools.export_compose import OUTPUT, render

CFG = {
    "metas": {"Renda Fixa": .65, "Ações Nacionais": .15, "Fundos Imobiliários": .10, "Ações Internacionais": .10},
    "rf_indexadores": {"Pós (Selic/CDI)": .5, "IPCA+": .3, "Prefixado": .2},
    "rf_indexador_por_ticker": {"NB1011": "IPCA+"},
    "classe_por_ticker": {"NB1011": "Renda Fixa", "GPOS11": "Renda Fixa"},
    "reserva": {"meta": 10000, "regras": ["GPOS11", "NU FINANCEIRA"]},
    "categorias_internas": ["Investments"],
    "precos_medios": [{"ticker": "ITUB4", "instituicao": "Nubank", "preco": 40},
                      {"ticker": "GPOS11", "instituicao": "Itaú", "preco": 25}],
    "compras_pendentes": [{"ticker": "GPOS11", "instituicao": "Itaú", "quantidade": 100, "preco": 26, "qtd_antes": 100}],
    "posicoes_manuais": [{"nome": "PGBL", "instituicao": "BTG Pactual", "classe": "Renda Fixa",
                          "aplicado": 900, "saldo": 1000, "data": "2026-12-02"}],
    "notas_auvp": {"ITUB4": 13},
}


def raw():
    return {"fetchedAt": "2026-12-02T08:00:05", "items": [
        {"institution": "Nubank", "accounts": [
            {"name": "Conta", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "balance": 500, "transactions": [
                {"date": "2026-12-01T12:00:00Z", "amount": -200, "category": "Groceries", "description": "Mercado"},
                {"date": "2026-12-01T12:00:00Z", "amount": -1000, "category": "Investments", "description": "Aplicação"},
                {"date": "2026-11-10T12:00:00Z", "amount": 3000, "category": "Salary", "description": "Salário"}]},
            {"name": "Cartão", "type": "CREDIT", "subtype": "CREDIT_CARD", "balance": 300, "transactions": [
                {"date": "2026-11-20T12:00:00Z", "amount": 150, "category": "Eating out", "description": "Jantar"}]}],
         "investments": [
            {"type": "EQUITY", "subtype": "STOCK", "code": "ITUB4F", "name": "ITUB4", "quantity": 50, "value": 44, "balance": 2200},
            {"type": "ETF", "code": "NB1011", "name": "NB1011", "quantity": 10, "value": 50, "balance": 500},
            {"type": "FIXED_INCOME", "subtype": "CDB", "name": "CDB - NU FINANCEIRA", "balance": 6000, "amountOriginal": 5000,
             "rate": 100, "rateType": "CDI", "dueDate": "2027-12-02T00:00:00Z"},
            {"type": "FIXED_INCOME", "subtype": "CDB", "name": "CDB resgatado", "balance": 9999, "status": "TOTAL_WITHDRAWAL"}]},
        {"institution": "Itaú", "accounts": [], "investments": [
            {"type": "EQUITY", "subtype": "REAL_ESTATE_FUND", "code": "HGLG11", "name": "HGLG11", "quantity": 2, "value": 150, "balance": 300},
            {"type": "EQUITY", "code": "GPOS11", "name": "GPOS11", "quantity": 100, "value": 26, "balance": 2600,
             "isin": "BRGPOSCTF000"}]}]}


def test_painel_segue_as_regras_da_planilha():
    p = carteira.montar(raw(), CFG, date(2026, 12, 2))
    # GPOS11: 100 cotas + 100 em liquidação a R$ 26 = reserva de 5.200; mais o CDB de 6.000
    assert p["reserva"]["valor"] == 11200 and p["reserva"]["falta"] == 0
    assert p["diagrama"] == 2200 + 500 + 1000 + 300
    assert p["patrimonio"] == p["diagrama"] + 11200 + 500
    classes = {c["nome"]: c for c in p["classes"]}
    assert classes["Renda Fixa"]["valor"] == 1500 and classes["Ações Nacionais"]["valor"] == 2200
    assert classes["Fundos Imobiliários"]["para_atingir"] == pytest.approx(.10 * 4000 - 300)
    assert {i["nome"]: i["valor"] for i in p["indexadores"]} == {"Pós (Selic/CDI)": 1000, "IPCA+": 500, "Prefixado": 0}
    itub = next(a for a in p["rv"] if a["ticker"] == "ITUB4")
    assert (itub["custo"], itub["lucro"], itub["nota"]) == (2000, 200, 13)
    gpos = next(a for a in p["rv"] if a["ticker"] == "GPOS11")
    assert gpos["quantidade"] == 200 and gpos["preco_medio"] == pytest.approx(25.5)
    assert all(a["nome"] != "CDB resgatado" for a in p["rf"])
    cdb = next(a for a in p["rf"] if a["nome"].startswith("CDB"))
    assert (cdb["taxa"], cdb["dias"], cdb["rendimento"]) == ("100% CDI", 365, 1000)
    assert p["gastos"]["meses"] == ["2026-11", "2026-12"]
    assert p["gastos"]["consumo"] == [150, 200] and p["gastos"]["total"] == [150, 1200]


def test_cotacao_substitui_o_preco_da_pluggy():
    cotacoes = {"ITUB4": {"preco": 45.0, "anterior": 44.0, "hora": "2026-12-02T15:40"}}
    p = carteira.montar(raw(), CFG, date(2026, 12, 2), cotacoes)
    itub = next(a for a in p["rv"] if a["ticker"] == "ITUB4")
    assert (itub["preco"], itub["valor"], itub["lucro"], itub["ao_vivo"]) == (45.0, 2250, 250, True)
    assert itub["var_dia"] == pytest.approx(45 / 44 - 1) and itub["ganho_dia"] == pytest.approx(50)
    assert next(c for c in p["classes"] if c["nome"] == "Ações Nacionais")["valor"] == 2250
    assert p["patrimonio"] == 4000 + 50 + 11200 + 500
    assert p["rv_total"]["ganho_dia"] == pytest.approx(50) and p["cotado_em"] == datetime(2026, 12, 2, 15, 40)
    assert p["sem_cotacao"] == ["GPOS11", "HGLG11", "NB1011"]
    sem = carteira.montar(raw(), CFG, date(2026, 12, 2))
    assert sem["cotado_em"] is None and sem["rv_total"]["var_dia"] is None and sem["sem_cotacao"] == []


def test_fundo_classificado_pelo_cnpj():
    dados = raw()
    dados["items"][1]["investments"].append(
        {"type": "MUTUAL_FUND", "subtype": "INVESTMENT_FUND", "code": "11.222.333/0001-44",
         "name": "Fundo Infra CDI FIRF", "balance": 1000})
    sem = carteira.montar(dados, CFG, date(2026, 12, 2))
    assert sem["avisos"] == ["11.222.333/0001-44 ainda não tem classe definida em carteira.json."]
    cfg = {**CFG, "classe_por_ticker": {**CFG["classe_por_ticker"], "11.222.333/0001-44": "Renda Fixa"}}
    p = carteira.montar(dados, cfg, date(2026, 12, 2))
    assert p["avisos"] == []
    fundo = next(a for a in p["rf"] if a["nome"] == "Fundo Infra CDI FIRF")
    assert (fundo["classe"], fundo["indexador"]) == ("Renda Fixa", "Pós (Selic/CDI)")


def test_series_dos_infograficos():
    dados = raw()
    dados["items"][0]["accounts"][0]["transactions"] += [
        {"date": "2026-11-05T12:00:00Z", "amount": 40, "category": "Proceeds interests and dividends", "description": "JCP"},
        {"date": "2026-11-06T12:00:00Z", "amount": 500, "category": "Investments", "description": "Resgate"},
        {"date": "2027-01-10T12:00:00Z", "amount": -999, "category": "Groceries", "description": "Agendado"}]
    dados["items"][0]["investments"][2]["issuer"] = "NU FINANCEIRA S.A."
    p = carteira.montar(dados, CFG, date(2026, 12, 2))
    assert sum(f["valor"] for f in p["composicao"]) == pytest.approx(p["patrimonio"])
    assert {i["nome"]: i["total"] for i in p["instituicoes"]} == {"Nubank": 8700, "Itaú": 5500, "BTG Pactual": 1000}
    assert p["vencimentos"] == [{"ano": 2027, "reserva": 6000, "diagrama": 0}]
    assert p["emissores"] == [{"nome": "NU FINANCEIRA S.A.", "valor": 6000, "pct": 6000 / 250000}]
    assert [a["nome"] for a in p["proximos_vencimentos"]] == ["CDB - NU FINANCEIRA"]
    fluxo = p["fluxo"]
    assert fluxo["meses"] == ["2026-11", "2026-12"]  # o lançamento agendado para 2027 fica fora
    assert (fluxo["proventos"], fluxo["aplicacoes"], fluxo["resgates"]) == ([40, 0], [0, 1000], [500, 0])
    assert p["gastos"]["meses"] == ["2026-11", "2026-12"]
    assert p["gastos_topo"][-1] == {"mes": "2026-12", "categorias": [("Groceries", 200)]}


def test_historico_guarda_um_ponto_por_dia(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    (tmp_path / "carteira.json").write_text(json.dumps(CFG), encoding="utf-8")
    pluggy.gravar(pluggy.arquivo_dados(), raw())
    pluggy.registrar_historico()
    pluggy.registrar_historico()
    amanha = raw()
    amanha["fetchedAt"] = "2026-12-03T08:00:04"
    pluggy.gravar(pluggy.arquivo_dados(), amanha)
    pluggy.registrar_historico()
    pontos = pluggy.historico()
    assert [p["data"] for p in pontos] == ["2026-12-02", "2026-12-03"]
    assert pontos[0]["patrimonio"] == 4000 + 11200 + 500 and pontos[0]["classes"]["Renda Fixa"] == 1500


def test_compra_liquidada_deixa_de_somar_e_avisa():
    dados = raw()
    dados["items"][1]["investments"][1].update(quantity=200, balance=5200)
    p = carteira.montar(dados, CFG, date(2026, 12, 2))
    assert next(a for a in p["rv"] if a["ticker"] == "GPOS11")["quantidade"] == 200
    assert any("já liquidou" in aviso for aviso in p["avisos"])


def test_agenda_das_8h(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    antes = datetime(2026, 12, 3, 7, 59, tzinfo=pluggy.FUSO)
    depois = datetime(2026, 12, 3, 8, 1, tzinfo=pluggy.FUSO)
    assert pluggy.ultima_marca(antes) == datetime(2026, 12, 2, 8, 0, tzinfo=pluggy.FUSO)
    assert pluggy.ultima_marca(depois) == datetime(2026, 12, 3, 8, 0, tzinfo=pluggy.FUSO)
    assert not pluggy.dados_em_dia(antes)
    pluggy.gravar(pluggy.arquivo_dados(), {"fetchedAt": "2026-12-02T08:00:05", "items": []})
    assert pluggy.dados_em_dia(antes) and not pluggy.dados_em_dia(depois)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    (tmp_path / "carteira.json").write_text(json.dumps(CFG), encoding="utf-8")
    app = create_app({"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True})
    return app.test_client()


def entrar(client):
    client.get("/login")
    with client.session_transaction() as sessao:
        token = sessao["csrf"]
    return client.post("/login", data={"password": "senha-de-teste-123", "csrf_token": token})


def test_painel_exige_senha_e_mostra_a_carteira(client, tmp_path):
    assert client.get("/").status_code == 302
    assert client.post("/atualizar").status_code == 302
    assert entrar(client).status_code == 302
    assert "Ainda não há dados" in client.get("/").get_data(as_text=True)
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw())
    pluggy.registrar_historico()
    paginas = {rota: client.get(rota).get_data(as_text=True) for rota in ("/", "/posicoes", "/movimento")}
    for rota, trechos in {"/": ("Patrimônio total", "meta 65%", "O histórico começa hoje"),
                          "/posicoes": ("ITUB4", "CDB - NU FINANCEIRA", "+100 em liquidação", "Nota AUVP"),
                          "/movimento": ("Mercado", "Consumo por mês", "Proventos recebidos")}.items():
        for trecho in trechos:
            assert trecho in paginas[rota], (rota, trecho)
        embutido = paginas[rota].split('<script id="dados" type="application/json">')[1].split("</script>")[0]
        assert json.loads(embutido)["patrimonio"] == 4000 + 11200 + 500
    assert client.post("/atualizar", data={"csrf_token": "errado"}).status_code == 403


def test_compose_do_easypanel_esta_atualizado():
    if not OUTPUT.exists():  # o compose fica fora do Git, porque leva os dados reais da carteira
        pytest.skip("rode python tools/export_compose.py para gerar o compose")
    assert OUTPUT.read_text(encoding="utf-8") == render()


def test_teto_da_reserva_e_venda_pendente():
    import copy
    cfg = copy.deepcopy(CFG)
    cfg["reserva"]["excedente_ordem"] = ["GPOS11"]
    cfg["compras_pendentes"].append({"ticker": "HGLG11", "instituicao": "Itaú", "quantidade": -2, "preco": 0,
                                     "qtd_antes": 2})
    p = carteira.montar(raw(), cfg, date(2026, 12, 2))
    # reserva bruta 11.200: 1.200 acima da meta = 46 cotas de GPOS11 (1.196) + 4 do CDB
    assert p["reserva"]["valor"] == pytest.approx(10000)
    gpos = sorted((a["quantidade"], a["classe"]) for a in p["rv"] if a["ticker"] == "GPOS11")
    assert gpos == [(46, "Renda Fixa"), (154, carteira.RESERVA)]
    assert {i["nome"]: i["valor"] for i in p["indexadores"]}["Pós (Selic/CDI)"] == pytest.approx(1000 + 1200)
    assert not any(a["ticker"] == "HGLG11" for a in p["rv"])


TOKEN = "token-do-app-com-mais-de-32-caracteres"


def test_api_do_app_exige_token(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    monkeypatch.delenv("OPENCHRIS_APP_TOKEN", raising=False)
    (tmp_path / "carteira.json").write_text(json.dumps(CFG), encoding="utf-8")
    base = {"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True}
    assert create_app(base).test_client().get("/api/painel").status_code == 404  # sem token, sem API
    client = create_app({**base, "APP_TOKEN": TOKEN}).test_client()
    assert client.get("/api/painel").status_code == 401
    assert client.get("/api/painel", headers={"Authorization": "Bearer errado"}).status_code == 401
    assert client.post("/api/atualizar").status_code == 401
    vazio = client.get("/api/painel", headers={"Authorization": f"Bearer {TOKEN}"}).get_json()
    assert vazio["painel"] is None
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw())
    pluggy.registrar_historico()
    dados = client.get("/api/painel", headers={"Authorization": f"Bearer {TOKEN}"}).get_json()
    p = dados["painel"]
    assert p["patrimonio"] == 4000 + 11200 + 500 and p["atualizado_em"].startswith("2026-12-02")
    assert {c["nome"] for c in p["classes"]} >= {"Renda Fixa", "Ações Nacionais"}
    assert dados["historico"][0]["patrimonio"] == p["patrimonio"]
    assert dados["cores"]["Renda Fixa"] and dados["categorias"]["Groceries"] == "Mercado"
    assert any(l["data"] == "2026-12-01" for l in p["lancamentos"])


def test_prejuizo_a_compensar_por_grupo():
    from openchris import imposto
    cfg = {**CFG, "ir": {"prejuizo_anterior": {"acoes": 100, "fii": 0, "day_trade": 0}},
           "precos_medios": CFG["precos_medios"] + [{"ticker": "HGLG11", "instituicao": "Itaú", "preco": 160}]}
    vendas = [
        # FII: prejuízo de 2 × (150 − 160) − 1 = −21
        {"id": "a", "data": "2026-10-05", "ticker": "HGLG11", "instituicao": "Itaú", "quantidade": 2, "preco": 150, "custos": 1},
        # Ações: lucro de 10 × 4 = 40 com vendas abaixo de 20 mil, isento, não consome prejuízo
        {"id": "b", "data": "2026-10-06", "ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 10, "preco": 44},
        # Ações: lucro de 500 × 4 = 2.000 com 22 mil vendidos, tributável; compensa os 100 anteriores
        {"id": "c", "data": "2026-11-06", "ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 500, "preco": 44},
        # FII: lucro de 30 consome 21 de prejuízo e paga 20% sobre 9
        {"id": "d", "data": "2026-11-07", "ticker": "HGLG11", "instituicao": "Itaú", "quantidade": 1, "preco": 190},
        {"id": "e", "data": "2026-11-08", "ticker": "XPTO11", "quantidade": 1, "preco": 10, "preco_medio": 12},
    ]
    ir = imposto.calcular(vendas, cfg, raw(), date(2026, 12, 5))
    g = {x["chave"]: x for x in ir["grupos"]}
    assert g["acoes"]["isento"] == 40 and g["acoes"]["compensado"] == 100 and g["acoes"]["saldo"] == 0
    assert g["acoes"]["imposto"] == pytest.approx(1900 * .15)
    assert g["fii"]["gerado"] == 21 and g["fii"]["compensado"] == 21 and g["fii"]["saldo"] == 0
    assert g["fii"]["imposto"] == pytest.approx(9 * .20)
    xpto = next(v for v in ir["vendas"] if v["ticker"] == "XPTO11")
    assert xpto["falta"] == ["grupo"] and any("XPTO11" in a for a in ir["avisos"])
    # Só o prejuízo: 2 HGLG11 vendidas com perda
    so_perda = imposto.calcular(vendas[:1], cfg, raw(), date(2026, 12, 5))
    assert so_perda["total"] == 121 and so_perda["meses"][0]["saldo"] == 21


def test_vendas_no_site_e_no_app(tmp_path, monkeypatch):
    """As vendas entram pela Pluggy; o site e o app só mostram e removem."""
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    (tmp_path / "carteira.json").write_text(json.dumps(CFG), encoding="utf-8")
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw())
    pluggy.gravar(tmp_path / "vendas.json", [{"id": "a1b2c3d4", "data": "2026-12-04", "ticker": "ITUB4", "instituicao": "Nubank",
                                              "quantidade": 10, "preco": 35.5, "preco_medio": 40, "custos": 0}])
    app = create_app({"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True,
                      "APP_TOKEN": TOKEN})
    client = app.test_client()
    with client.session_transaction() as s:
        s["csrf"] = "x"
    client.post("/login", data={"password": "senha-de-teste-123", "csrf_token": "x"})
    with client.session_transaction() as s:
        csrf = s["csrf"]
    pagina = client.get("/imposto").get_data(as_text=True)
    assert "ITUB4" in pagina and "R$ 45,00" in pagina  # prejuízo de 10 × (35,50 − 40)
    assert 'id="form-venda"' not in pagina
    assert client.post("/imposto/vendas", data={"csrf_token": csrf}).status_code in (404, 405)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    primeira = client.get("/api/painel", headers=auth)
    ir = primeira.get_json()["painel"]["imposto"]
    assert ir["total"] == 45 and ir["vendas"][0]["preco_medio"] == 40
    assert client.get("/api/painel", headers={**auth, "If-None-Match": primeira.headers["ETag"]}).status_code == 304
    assert client.post("/api/vendas", headers=auth, json={}).status_code in (404, 405)
    r = client.post(f"/api/vendas/{ir['vendas'][0]['id']}/remover", headers=auth)
    assert r.get_json()["painel"]["imposto"]["total"] == 0


def test_preco_medio_automatico(tmp_path, monkeypatch):
    from openchris import custos, imposto
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    cfg = {**CFG, "compras_pendentes": [{"ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 50, "preco": 46, "qtd_antes": 50}]}
    hoje = date(2026, 12, 5)
    assert custos.reconciliar(raw(), cfg, hoje) == []  # primeira leitura vira a base
    assert custos.precos(custos.carregar())["ITUB4"] == 40
    # Compra liquidada: 50 ITUB4 ao preço da compra pendente; 2 HGLG11 sem pendente, pelo fechamento
    dia2 = raw()
    dia2["items"][0]["investments"][0]["quantity"] = 100
    dia2["items"][1]["investments"][0]["quantity"] = 4
    ops = custos.reconciliar(dia2, cfg, date(2026, 12, 8))
    assert {(o["ticker"], o["origem"], o["preco"]) for o in ops} == {("ITUB4", "compra pendente", 46), ("HGLG11", "estimado", 150)}
    assert custos.precos(custos.carregar())["ITUB4"] == 43
    # Venda de 30 ITUB4: vai para o contador com o preço médio de 43, preço estimado pelo fechamento (44)
    dia3 = json.loads(json.dumps(dia2))
    dia3["items"][0]["investments"][0]["quantity"] = 70
    venda = custos.reconciliar(dia3, cfg, date(2026, 12, 9))[0]
    assert (venda["tipo"], venda["qtd"], venda["preco_medio"]) == ("venda", 30, 43)
    ir = imposto.calcular(imposto.carregar(), cfg, dia3, date(2026, 12, 9))
    assert ir["vendas"][0]["resultado"] == pytest.approx(30) and any("detectada pela Pluggy" in a for a in ir["avisos"])
    # A nota diz 41: a correção vale para o livro e para o contador, e a venda não muda o preço médio
    assert custos.corrigir(venda["id"], 41.0)
    ir = imposto.calcular(imposto.carregar(), cfg, dia3, date(2026, 12, 9))
    assert ir["vendas"][0]["resultado"] == pytest.approx(-60) and ir["total"] == pytest.approx(60)
    assert not any("detectada pela Pluggy" in a for a in ir["avisos"])
    assert custos.precos(custos.carregar())["ITUB4"] == pytest.approx(43)
    livro = custos.carregar()
    assert custos.sem_pendentes_liquidadas(cfg, livro)["compras_pendentes"] == []
    p = carteira.montar(dia3, custos.sem_pendentes_liquidadas(cfg, livro), date(2026, 12, 9), precos=custos.precos(livro))
    assert next(a for a in p["rv"] if a["ticker"] == "ITUB4")["preco_medio"] == pytest.approx(43)
    # Venda lançada antes pela nota (vendas antigas do arquivo) não ganha uma cópia estimada quando a Pluggy a mostra
    nota = {"id": "n0ta0001", "data": "2026-12-10", "ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 20,
            "preco": 45, "preco_medio": 43, "custos": 0}
    pluggy.gravar(imposto.arquivo(), imposto.carregar() + [nota])
    dia4 = json.loads(json.dumps(dia3))
    dia4["items"][0]["investments"][0]["quantity"] = 50
    op = custos.reconciliar(dia4, cfg, date(2026, 12, 11))[0]
    itub = [v for v in imposto.carregar() if v["ticker"] == "ITUB4" and v["data"] == "2026-12-10"]
    assert len(itub) == 1 and not itub[0].get("estimado") and "confirmada pela Pluggy" in itub[0]["obs"]
    assert (op["id"], op["origem"], op["preco"]) == (nota["id"], "nota", 45)
    assert custos.precos(custos.carregar())["ITUB4"] == pytest.approx(43)


def test_operacao_estimada_avisa_e_e_corrigida_pela_api(tmp_path, monkeypatch):
    from openchris import custos
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    (tmp_path / "carteira.json").write_text(json.dumps(CFG), encoding="utf-8")
    custos.reconciliar(raw(), CFG, date(2026, 12, 5))  # base
    dia2 = raw()
    dia2["items"][1]["investments"][0]["quantity"] = 4  # +2 HGLG11, sem compra pendente: preço estimado
    op = custos.reconciliar(dia2, CFG, date(2026, 12, 8))[0]
    pluggy.gravar(pluggy.arquivo_dados(), dia2)
    client = create_app({"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True,
                         "APP_TOKEN": TOKEN}).test_client()
    auth = {"Authorization": f"Bearer {TOKEN}"}
    avisos = client.get("/api/painel", headers=auth).get_json()["painel"]["avisos"]
    assert any(a.startswith("HGLG11 (Itaú): compra de 2 cotas detectada pela Pluggy em 08/12/2026") for a in avisos)
    assert client.post(f"/api/operacoes/{op['id']}", json={"preco": 148.5}).status_code == 401
    assert client.post(f"/api/operacoes/{op['id']}", headers=auth, json={"preco": "x"}).status_code == 400
    assert client.post("/api/operacoes/naoexiste", headers=auth, json={"preco": 1}).status_code == 404
    r = client.post(f"/api/operacoes/{op['id']}", headers=auth, json={"preco": 148.5, "data": "2026-12-04"})
    p = r.get_json()["painel"]
    corrigida = next(o for o in p["custos"]["operacoes"] if o["id"] == op["id"])
    assert (corrigida["preco"], corrigida["data"], corrigida["origem"]) == (148.5, "2026-12-04", "corrigido")
    assert not any("detectada pela Pluggy" in a for a in p["avisos"])


def test_aporte_divide_pela_carteira_inteira():
    from openchris import aporte
    assert aporte.nivelar({"a": 10, "b": 6, "c": 1}, 5) == {"a": 4.5, "b": 0.5}  # a maior falta primeiro
    assert aporte.nivelar({"a": 10, "b": 6}, 20) == {"a": 10, "b": 6}
    p = carteira.montar(raw(), CFG, date(2026, 12, 2))  # diagrama de 4.000: RF 1.500, ações 2.200, FII 300
    a = aporte.calcular(p, CFG, 1000)
    assert a["reserva"] == 0  # reserva já completa
    assert {c["nome"]: c["aporte"] for c in a["classes"] if c["aporte"]} == {"Renda Fixa": 1000}
    assert {i["nome"]: i["aporte"] for i in a["renda_fixa"]} == {"Prefixado": 500, "Pós (Selic/CDI)": 250, "IPCA+": 250}
    # Com mais dinheiro, renda fixa e internacional ficam igualmente perto da meta; FII fora do aporte não recebe
    cfg = {**CFG, "aporte": {"fora": ["Fundos Imobiliários"]}, "classe_por_ticker": {**CFG["classe_por_ticker"], "IVVB11": "Ações Internacionais"}}
    a = aporte.calcular(p, cfg, 5000)
    assert {c["nome"]: c["aporte"] for c in a["classes"] if c["aporte"]} == {"Renda Fixa": 4225, "Ações Internacionais": 775}
    assert a["etfs"] == {"Ações Internacionais": ["IVVB11"]} and a["fora"] == ["Fundos Imobiliários"]
    assert next(c for c in a["classes"] if c["nome"] == "Fundos Imobiliários")["fora"]
    # A reserva vem primeiro
    p = carteira.montar(raw(), {**CFG, "reserva": {**CFG["reserva"], "meta": 12000}}, date(2026, 12, 2))
    a = aporte.calcular(p, CFG, 1000)
    assert (a["reserva"], a["diagrama"]) == (800, 200)
    assert round(a["reserva"] + sum(c["aporte"] for c in a["classes"]), 2) == 1000


def test_aporte_no_site_e_no_app(client, tmp_path):
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw())
    entrar(client)
    pagina = client.get("/?aporte=1.000,00").get_data(as_text=True)
    assert 'id="aporte"' in pagina and 'Prefixado <span class="din">R$ 500,00</span>' in pagina
    assert "Compras e vendas desde" not in client.get("/posicoes").get_data(as_text=True)
    assert "não é um número" in client.get("/?aporte=abc").get_data(as_text=True)


# --- Aba Ações ------------------------------------------------------------------------------------

CFG_ACOES = {**CFG, "classe_por_ticker": {**CFG["classe_por_ticker"], "BTER11": "Ações Nacionais"},
             "precos_medios": CFG["precos_medios"] + [
                 {"ticker": "BRAP4", "instituicao": "Itaú", "preco": 18}, {"ticker": "BBAS3", "instituicao": "Itaú", "preco": 25},
                 {"ticker": "BTER11", "instituicao": "Nubank", "preco": 21}],
             "acoes": {"ativos": ["itub4", "PETR4"], "prazo_venda_meses": 12, "corretora": "Nubank", "ativado_em": "2025-12-01"}}


def raw_acoes():
    dados = raw()
    dados["items"][1]["investments"] += [
        {"type": "EQUITY", "subtype": "STOCK", "code": "BRAP4", "name": "BRAP4", "quantity": 10, "value": 20, "balance": 200},
        {"type": "EQUITY", "subtype": "STOCK", "code": "BBAS3", "name": "BBAS3", "quantity": 10, "value": 20, "balance": 200}]
    dados["items"][0]["investments"].append(
        {"type": "ETF", "code": "BTER11", "name": "BTER11", "quantity": 10, "value": 20, "balance": 200})
    return dados


def test_acoes_monta_vendas_e_compras(tmp_path, monkeypatch):
    from openchris import acoes
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    assert acoes.lista(CFG_ACOES) == ["ITUB4", "PETR4"] and acoes.referencia(CFG_ACOES) == "AUVP11"
    assert acoes.calcular({"rv": []}, CFG) is None  # sem carteira-alvo, sem aba
    p = carteira.montar(raw_acoes(), CFG_ACOES, date(2026, 11, 15))
    e = acoes.calcular(p, CFG_ACOES, date(2026, 11, 15), 1000, cotacoes={"PETR4": {"preco": 30}})
    assert {l["ticker"]: l["peso"] for l in e["linhas"]} == {"ITUB4": .5, "PETR4": .5}  # sem notas: pesos iguais
    assert e["descricao"] == "2 ações escolhidas, uma por setor, com peso pela nota AUVP"
    saindo = {s["ticker"]: s["situacao"] for s in e["saindo"]}
    # BRAP4 acima do preço médio: liberada; BBAS3 e BTER11 abaixo, dentro do prazo de 12 meses
    assert saindo == {"BRAP4": "liberada", "BBAS3": "aguardando", "BTER11": "aguardando"}
    assert e["recursos_vendas"] == 200 and e["dinheiro"] == 1200
    # Alvo sobre 2.200 de ITUB4 + 1.200: ITUB4 já passou do peso, tudo vai para PETR4 no fracionário
    assert e["compras"] == [{"ticker": "PETR4", "qtd": 40, "preco": 30, "valor": 1200, "codigo": "PETR4F"}]
    assert e["sobra"] == 0 and any("BRAP4 chegou ao preço médio" in a for a in e["avisos"])
    assert 0 < e["aderencia"] < e["aderencia_depois"] <= 1
    petr = next(l for l in e["linhas"] if l["ticker"] == "PETR4")
    assert petr["peso_depois"] > petr["peso_atual"] and e["resumo"].startswith("Este mês")
    assert next(s for s in e["saindo"] if s["ticker"] == "BRAP4")["progresso_preco"] == 1
    # Depois do prazo, a venda com prejuízo é sugerida; ETF não conta para o teto de R$ 20 mil
    e = acoes.calcular(p, CFG_ACOES, date(2026, 12, 6), cotacoes={"PETR4": {"preco": 30}})
    assert {s["ticker"]: s["situacao"] for s in e["saindo"]} == {"BRAP4": "liberada", "BBAS3": "prazo", "BTER11": "prazo"}
    # Com R$ 19.900 de ações vendidas no mês, a venda com lucro fica para o mês seguinte; a com prejuízo sai
    vendas = [{"data": "2026-12-02", "ticker": "ITUB4", "quantidade": 450, "preco": 44.2222}]
    e = acoes.calcular(p, CFG_ACOES, date(2026, 12, 6), cotacoes={"PETR4": {"preco": 30}}, vendas=vendas)
    situacao = {s["ticker"]: s["situacao"] for s in e["saindo"]}
    assert situacao["BRAP4"] == "adiada" and situacao["BBAS3"] == "prazo"
    assert any("mês que vem" in a for a in e["avisos"])


def test_acoes_pesos_pela_nota_auvp():
    from openchris import acoes
    cfg = {"acoes": {"ativos": ["ITUB4", "PETR4", "WEGE3", "BBSE3", "EGIE3"]},
           "notas_auvp": {"ITUB4": 10, "PETR4": 6, "WEGE3": 4, "BBSE3": -1}}
    pesos, sem_nota = acoes.pesos_de(cfg)
    # EGIE3 sem nota fica com a média das conhecidas (10, 6, 4 e 0 → 5); nota negativa dá peso zero
    assert sem_nota == ["EGIE3"] and pesos["BBSE3"] == 0
    assert pesos == {"ITUB4": pytest.approx(10 / 25), "PETR4": pytest.approx(6 / 25), "WEGE3": pytest.approx(4 / 25),
                     "BBSE3": 0, "EGIE3": pytest.approx(5 / 25)}
    assert acoes.pesos_de({"acoes": {"ativos": ["A", "B"]}, "notas_auvp": {"A": 0, "B": -2}})[0] == {"A": .5, "B": .5}


def test_acoes_pesos_fixos(tmp_path, monkeypatch):
    from openchris import acoes
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    cfg = {**CFG_ACOES, "notas_auvp": {"ITUB4": 10}, "acoes": {**CFG_ACOES["acoes"], "pesos": {"itub4": 30, "PETR4": 70}}}
    # valem os pesos fixos, não a nota; PETR4 sem nota não gera aviso, porque a média não é usada
    assert acoes.pesos_de(cfg) == ({"ITUB4": pytest.approx(.3), "PETR4": pytest.approx(.7)}, [])
    e = acoes.calcular(carteira.montar(raw_acoes(), cfg, date(2026, 11, 15)), cfg, date(2026, 11, 15), cotacoes={"PETR4": {"preco": 30}})
    assert e["pesos_fixos"] and e["descricao"].endswith("com peso definido à mão")
    assert [l["ticker"] for l in e["linhas"]] == ["PETR4", "ITUB4"] and e["linhas"][0]["nota"] is None
    # sem pesos, volta à nota
    assert acoes.pesos_de({**cfg, "acoes": {**cfg["acoes"], "pesos": {}}})[0] == {"ITUB4": .5, "PETR4": .5}
    for pesos, erro in (({"ITUB4": 100}, "Falta o peso de PETR4"), ({"ITUB4": 30, "PETR4": 69.5}, "somam 99,5%"),
                        ({"ITUB4": 30, "PETR4": 60, "VALE3": 10}, "VALE3, fora"), ({"ITUB4": "30", "PETR4": 70}, "0 a 100"),
                        ([30, 70], "objeto")):
        assert erro in carteira.validar_config({**cfg, "acoes": {**cfg["acoes"], "pesos": pesos}}), erro
    assert carteira.validar_config(cfg) is None


def test_enviar_carteira_mostra_mudanca_de_pesos():
    from tools.enviar_carteira import resumo
    fixa = {**CFG_ACOES, "acoes": {**CFG_ACOES["acoes"], "pesos": {"ITUB4": 30, "PETR4": 70}}}
    assert resumo(CFG_ACOES, fixa) == ["pesos: ITUB4 30%, PETR4 70%"]
    assert resumo(fixa, CFG_ACOES) == ["pesos: voltam a vir da nota AUVP"] and resumo(fixa, fixa) == []


def test_acoes_vendas_decididas(tmp_path, monkeypatch):
    from openchris import acoes
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    cfg = {**CFG_ACOES, "acoes": {**CFG_ACOES["acoes"], "vender": ["BBAS3"], "ativado_em": "2026-12-10"}}
    p = carteira.montar(raw_acoes(), cfg, date(2026, 12, 10))
    e = acoes.calcular(p, cfg, date(2026, 12, 10), 0, cotacoes={"PETR4": {"preco": 30}})
    # BBAS3 está abaixo do preço médio, mas a venda foi decidida; BTER11 continua esperando
    situacao = {s["ticker"]: s["situacao"] for s in e["saindo"]}
    assert situacao == {"BRAP4": "liberada", "BBAS3": "decidida", "BTER11": "aguardando"}
    assert {s["ticker"] for s in e["vender"]} == {"BRAP4", "BBAS3"} and e["recursos_vendas"] == 400


def test_comparativo_monta_as_series(tmp_path, monkeypatch):
    from openchris import comparativo
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    ts = [int(datetime(2026, 1, d, 15, tzinfo=pluggy.FUSO).timestamp()) for d in (5, 6, 7)]

    def baixar(url):
        if "yahoo" in url:
            precos = {"AUVP11": [10, 11, 12], "%5EBVSP": [100, 100, 110], "ITUB4": [20, None, 22], "PETR4": [30, 30, 27]}
            simbolo = url.split("/chart/")[1].split("?")[0].replace(".SA", "")
            return {"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [{"close": precos[simbolo]}],
                                                                        "adjclose": [{"adjclose": precos[simbolo]}]}}]}}
        if "sgs.12/" in url:
            return [{"data": "05/01/2026", "valor": "0.05"}, {"data": "06/01/2026", "valor": "0.05"}, {"data": "07/01/2026", "valor": "0.05"}]
        return [{"data": "01/12/2025", "dataFim": "01/01/2026", "valor": "0.6"}, {"data": "01/01/2026", "dataFim": "01/02/2026", "valor": "0.62"}]

    d = comparativo.montar(["ITUB4", "PETR4"], hoje=date(2026, 1, 7), baixar=baixar)
    assert d["inicio"] == "2026-01-05" and d["datas"] == ["2026-01-05", "2026-01-06", "2026-01-07"]
    assert d["series"]["AUVP11"] == [1, 1.1, 1.2] and d["series"]["Ibovespa"][-1] == 1.1
    assert d["acoes"]["ITUB4"] == [1, 1, 1.1]  # dia sem preço repete o anterior
    assert d["series"]["CDI"] == [1, pytest.approx(1.0005), pytest.approx(1.0005 ** 2)]
    pou = d["series"]["Poupança"]
    assert pou[0] == 1 and 1 < pou[1] < pou[2] < 1.0062
    assert comparativo.velho({}, ["ITUB4"]) and comparativo.velho({"atualizado": "2026-01-07T10:00", "acoes": {}}, ["ITUB4"])
    # app: mês a mês e acumulado no ano, a partir do último pregão do ano anterior
    dados = {"referencia": "AUVP11", "datas": ["2025-12-30", "2026-01-30", "2026-02-27", "2026-03-02"],
             "series": {"AUVP11": [1, 1.1, 1.21, 1.331], "Ibovespa": [1, 1, 1, 1], "CDI": [1, 1.01, 1.02, 1.03], "Poupança": [1, 1, 1, 1]},
             "acoes": {"ITUB4": [10, 11, 11, 11], "PETR4": [10, 10, 12, None]}}
    a = comparativo.no_ano(dados, {"ITUB4": .75, "PETR4": .25})
    assert a["ano"] == 2026 and a["desde"] == "2025-12-30" and [m["mes"] for m in a["meses"]] == ["2026-01", "2026-02", "2026-03"]
    assert a["meses"][0]["r"][0] == pytest.approx(.075) and a["meses"][0]["r"][1] == pytest.approx(.1)
    assert a["total"][1] == pytest.approx(.331) and a["total"][0] == pytest.approx(.075 + .25 * .0) and comparativo.no_ano({}, {}) is None


def test_relatorio_anual_do_imposto(tmp_path, monkeypatch):
    from openchris import custos, imposto
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    livro = {"base_em": "2025-06-01", "vista": {"ITUB4|Nubank": 100, "HGLG11|Itaú": 10},
             "posicoes": {"ITUB4": {"qtd": 100, "custo": 3000.0, "sem_custo": 0.0}, "HGLG11": {"qtd": 10, "custo": 1500.0, "sem_custo": 0.0}},
             "operacoes": [{"id": "a1", "data": "2026-03-10", "ticker": "ITUB4", "instituicao": "Nubank", "tipo": "compra", "qtd": 100, "preco": 40.0, "origem": "x"},
                           {"id": "a2", "data": "2026-05-05", "ticker": "ITUB4", "instituicao": "Nubank", "tipo": "venda", "qtd": 50, "preco": 30.0, "origem": "x"},
                           {"id": "a3", "data": "2027-02-01", "ticker": "HGLG11", "instituicao": "Itaú", "tipo": "venda", "qtd": 10, "preco": 160.0, "origem": "x"}]}
    assert custos.posicoes(livro, date(2025, 12, 31))["ITUB4"]["custo"] == 3000
    cfg = {"classe_por_ticker": {"HGLG11": "Fundos Imobiliários"}, "ir": {"prejuizo_anterior": {"acoes": 100}}}
    vendas = [{"id": "a2", "data": "2026-05-05", "ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 50, "preco": 30, "preco_medio": 35, "custos": 0},
              {"id": "b1", "data": "2026-08-03", "ticker": "ITUB4", "instituicao": "Nubank", "quantidade": 1000, "preco": 36, "preco_medio": 35, "custos": 0},
              {"id": "a3", "data": "2027-02-01", "ticker": "HGLG11", "instituicao": "Itaú", "quantidade": 10, "preco": 160, "preco_medio": 150, "custos": 0}]
    ir = imposto.calcular(vendas, cfg, {"items": []}, date(2027, 3, 1))
    assert imposto.anos(ir, livro, date(2027, 3, 1)) == [2027, 2026, 2025]
    r = imposto.anual(ir, livro, {"items": []}, cfg, 2026, date(2027, 3, 1))
    acoes = r["quadros"][0]
    assert r["fechado"] and acoes["saldo_inicial"] == 100 and len(acoes["meses"]) == 12
    assert acoes["meses"][4]["resultado"] == -250 and acoes["meses"][4]["saldo"] == 350       # maio: prejuízo vira saldo
    assert acoes["meses"][5]["saldo"] == 350 and acoes["meses"][5]["vendas"] == 0             # junho sem vendas carrega o saldo
    assert acoes["meses"][7]["compensado"] == 350 and acoes["meses"][7]["imposto"] == pytest.approx(650 * .15)  # agosto: R$ 36 mil vendidos
    assert acoes["saldo_final"] == 0 and r["imposto"] == pytest.approx(97.5) and r["darfs"][0]["mes"] == "Agosto"
    bens = {b["ticker"]: b for b in r["bens"]}
    assert bens["ITUB4"]["custo"] == pytest.approx(5250) and bens["ITUB4"]["anterior"] == 3000 and (bens["ITUB4"]["grupo"], bens["ITUB4"]["codigo"]) == ("03", "01")
    assert bens["HGLG11"]["custo"] == 1500 and (bens["HGLG11"]["grupo"], bens["HGLG11"]["codigo"]) == ("07", "03")
    assert "150 ações de ITUB4, custódia Nubank, custo médio de R$ 35,00." == bens["ITUB4"]["discriminacao"]
    assert len(r["vendas"]) == 2 and r["custo_anterior"] == 4500 and not r["avisos"]
    # ano em andamento: meses futuros marcados e aviso; livro mais novo que a virada do ano
    r27 = imposto.anual(ir, livro, {"items": []}, cfg, 2027, date(2027, 3, 1))
    assert not r27["fechado"] and r27["quadros"][2]["meses"][3]["futuro"] and {b["ticker"]: (b["anterior"], b["custo"]) for b in r27["bens"]}["HGLG11"] == (1500, 0)  # vendido no ano: zera
    assert r27["quadros"][2]["meses"][1]["imposto"] == pytest.approx(20) and "ainda não terminou" in r27["avisos"][0]
    r25 = imposto.anual(ir, livro, {"items": []}, cfg, 2025, date(2027, 3, 1))
    assert all(b["anterior"] is None for b in r25["bens"]) and any("declaração anterior" in a for a in r25["avisos"])


def test_relatorio_anual_no_site(client, tmp_path):
    c = client
    entrar(c)
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw())
    pagina = c.get("/imposto/ano").get_data(as_text=True)
    assert "Renda variável, mês a mês" in pagina and "Bens e Direitos" in pagina and 'data-grafico="irMeses"' in pagina
    assert "Baixar planilha" in pagina and "Relatório do ano para a declaração" in c.get("/imposto").get_data(as_text=True)
    assert c.get("/imposto/ano?ano=abc").status_code == 200 and c.get("/imposto/ano?ano=1900").status_code == 200
    planilha = c.get("/imposto/ano.csv")
    texto = planilha.get_data(as_text=True)
    assert planilha.status_code == 200 and "attachment" in planilha.headers["Content-Disposition"] and planilha.mimetype == "text/csv"
    assert texto.startswith("\ufeffOpenChris") and "RENDA VARIÁVEL" in texto and "BENS E DIREITOS" in texto


def test_acoes_no_site_e_no_app(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    from openchris import comparativo, cotacoes
    precos = {"ITUB4": 40.0, "PETR4": 30.0}
    monkeypatch.setattr(cotacoes, "cotar", lambda t: {"preco": precos[t], "anterior": None, "hora": "2026-12-06T10:00"} if t in precos else None)
    monkeypatch.setattr(comparativo, "garantir", lambda tickers, ref: {})
    (tmp_path / "carteira.json").write_text(json.dumps(CFG_ACOES), encoding="utf-8")
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw_acoes())
    client = create_app({"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True,
                         "APP_TOKEN": TOKEN}).test_client()
    entrar(client)
    pagina = client.get("/acoes?aporte=1.000,00").get_data(as_text=True)
    for trecho in ("Aderência à carteira-alvo", "PETR4", "BBAS3", "Saindo da carteira", 'href="/acoes"',
                   'data-grafico="acoesAderencia"', 'data-grafico="acoesPesos"', 'data-grafico="acoesSaindo"',
                   'data-grafico="acoesCompras"', "Copiar ordens", "PETR4F", "Carteira-alvo × AUVP11"):
        assert trecho in pagina, trecho
    pesos = json.loads(pagina.split('<script id="dados" type="application/json">')[1].split("</script>")[0])["acoes"]["pesos"]
    assert {x["t"] for x in pesos if x["alvo"] == 0} == {"BRAP4", "BBAS3", "BTER11"}  # o que você tem fora do alvo
    assert "fora da carteira-alvo" in pagina and pagina.count("BRAP4 chegou ao preço médio") == 1
    assert "não é um número" in client.get("/acoes?aporte=abc").get_data(as_text=True)
    antigo = client.get("/espelho?aporte=10")
    assert antigo.status_code == 301 and antigo.headers["Location"].endswith("/acoes?aporte=10")
    h = {"Authorization": f"Bearer {TOKEN}"}
    corpo = client.get("/api/painel", headers=h).get_json()
    assert corpo["painel"]["acoes"]["linhas"][0]["ticker"] == "ITUB4"
    assert corpo["painel"]["espelho"] == corpo["painel"]["acoes"]  # nome antigo, para o app já instalado
    assert any("BRAP4 chegou ao preço médio" in a for a in corpo["painel"]["avisos"])
    for rota in ("/api/acoes", "/api/espelho"):
        resposta = client.get(rota + "?aporte=1000,00", headers=h).get_json()
        plano = resposta["acoes"]
        assert resposta["espelho"] == plano and plano["aporte"] == 1000 and plano["compras"]
        assert plano["saindo"][0]["limite"][:4].isdigit()
        assert client.get(rota + "?aporte=abc", headers=h).status_code == 400
        assert client.get(rota).status_code == 401


def test_carteira_salva_no_servidor_sem_deploy(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.delenv("PLUGGY_CLIENT_ID", raising=False)
    from openchris import carteira, comparativo, cotacoes
    precos = {"ITUB4": 40.0, "PETR4": 30.0, "SAPR4": 6.5}
    monkeypatch.setattr(cotacoes, "cotar", lambda t: {"preco": precos[t], "anterior": None, "hora": "2026-12-10T10:00"} if t in precos else None)
    monkeypatch.setattr(comparativo, "garantir", lambda tickers, ref: {})
    monkeypatch.setenv("OPENCHRIS_CARTEIRA", json.dumps(CFG_ACOES))
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw_acoes())
    c = create_app({"OWNER_PASSWORD": "senha-de-teste-123", "SESSION_COOKIE_SECURE": False, "TESTING": True,
                    "APP_TOKEN": TOKEN}).test_client()
    entrar(c)
    with c.session_transaction() as s:
        csrf = s["csrf"]
    pagina = c.get("/acoes/carteira").get_data(as_text=True)
    assert "variável OPENCHRIS_CARTEIRA" in pagina and 'name="alvo"' in pagina and "ITUB4" in pagina
    assert 'href="/acoes/carteira"' in c.get("/acoes").get_data(as_text=True)
    # ticker inválido, repetido e sem cotação não salvam
    for alvo, erro in (("ITUB4 11\nxx", "não parece um ticker"), ("ITUB4\nITUB4", "duas vezes"),
                       ("ITUB4 11\nZZZZ3 2", "Sem cotação"), ("ITUB4 onze", "não é um número"),
                       ("ITUB4 11 60%\nPETR4 6", "Falta o peso de PETR4"), ("ITUB4 11 60%\nPETR4 6 30%", "somam 90%"),
                       ("ITUB4 11 60\nPETR4 6 40", "nota peso%")):
        r = c.post("/acoes/carteira", data={"csrf_token": csrf, "alvo": alvo})
        assert r.status_code == 303 and erro in c.get("/acoes/carteira").get_data(as_text=True), erro
    assert not carteira.arquivo_config().exists()
    # salva: troca a lista e as notas, vale na hora
    r = c.post("/acoes/carteira", data={"csrf_token": csrf, "alvo": "itub4 11\nPETR4; 6\nSAPR4 5", "vender": "BRAP4"})
    assert r.status_code == 303 and r.headers["Location"].endswith("/acoes")
    cfg = carteira.carregar_config()
    assert cfg["acoes"]["ativos"] == ["ITUB4", "PETR4", "SAPR4"] and cfg["acoes"]["vender"] == ["BRAP4"]
    assert cfg["notas_auvp"]["SAPR4"] == 5 and cfg["classe_por_ticker"] == CFG_ACOES["classe_por_ticker"]
    h = {"Authorization": f"Bearer {TOKEN}"}
    assert [l["ticker"] for l in c.get("/api/painel", headers=h).get_json()["painel"]["acoes"]["linhas"]] == ["ITUB4", "PETR4", "SAPR4"]
    assert "Salva no servidor" in c.get("/acoes/carteira").get_data(as_text=True)
    # pesos fixos pelo site: aparecem na edição, valem no plano e somem quando as porcentagens são apagadas
    c.post("/acoes/carteira", data={"csrf_token": csrf, "alvo": "ITUB4 11 20%\nPETR4 6 49,5 %\nSAPR4 30,5%"})
    assert "ITUB4 11 20%\nPETR4 6 49.5%\nSAPR4 5 30.5%" in c.get("/acoes/carteira").get_data(as_text=True)
    plano = c.get("/api/painel", headers=h).get_json()["painel"]["acoes"]
    assert {l["ticker"]: round(l["peso"], 3) for l in plano["linhas"]} == {"ITUB4": .2, "PETR4": .495, "SAPR4": .305}
    assert "definido à mão" in c.get("/acoes").get_data(as_text=True)
    c.post("/acoes/carteira/desfazer", data={"csrf_token": csrf})
    assert not carteira.carregar_config()["acoes"].get("pesos")
    # API: lê, recusa JSON incompleto, substitui; desfazer volta à versão anterior
    corpo = c.get("/api/carteira", headers=h).get_json()
    assert corpo["origem"]["fonte"] == "servidor" and corpo["carteira"]["acoes"]["ativos"][-1] == "SAPR4"
    assert c.post("/api/carteira", headers=h, json={"metas": {}}).status_code == 400
    assert c.post("/api/carteira", json=CFG_ACOES).status_code == 401
    novo = {**CFG_ACOES, "notas_auvp": {"ITUB4": 9}}
    assert c.post("/api/carteira", headers=h, json=novo).get_json()["ok"]
    assert carteira.carregar_config()["notas_auvp"] == {"ITUB4": 9} and len(carteira.versoes_config()) == 1
    c.post("/acoes/carteira/desfazer", data={"csrf_token": csrf})
    assert carteira.carregar_config()["notas_auvp"]["SAPR4"] == 5 and not carteira.versoes_config()
    assert c.post("/acoes/carteira", data={"alvo": "ITUB4"}).status_code == 403  # sem CSRF


# --- Negociações da Pluggy e últimos aportes --------------------------------------------------------
def neg(ident, tipo, quando, qtd, preco):
    return {"id": ident, "tipo": tipo, "data": quando, "quantidade": qtd, "preco": preco, "valor": qtd * preco, "descricao": None}


def raw_negociado(*negociacoes, **campos):
    """GPOS11 com 100 cotas, em posição de 04/12."""
    dados = raw()
    dados["fetchedAt"] = "2026-12-20T08:00:00"
    dados["items"][1]["investments"][1].update(
        {"id": "g", "date": "2026-12-04T03:00:00Z", "negociacoes": list(negociacoes), **campos})
    return dados


SEM_PENDENTE = {**CFG, "compras_pendentes": []}


def cotas(dados, tk="GPOS11"):
    p = carteira.montar(dados, SEM_PENDENTE, date(2026, 12, 20))
    return sum(a["quantidade"] for a in p["rv"] if a["ticker"] == tk), p


def test_negociacao_posterior_corrige_a_posicao_atrasada():
    compra = neg("c", "BUY", "2026-12-17", 50, 27)
    qtd, p = cotas(raw_negociado(neg("a", "BUY", "2026-12-02", 100, 25), compra, neg("r", "SELL", "2026-12-18", 100, 0)))
    assert qtd == 150 and p["reserva"]["valor"] == 6000 + 150 * 26  # rendimento sem preço não é venda
    # A Pluggy alcançou o pregão: não conta em dobro
    assert cotas(raw_negociado(compra, quantity=150, date="2026-12-18T03:00:00Z"))[0] == 150
    # Venda de tudo: a posição some
    assert cotas(raw_negociado(neg("v", "SELL", "2026-12-07", 100, 26)))[0] == 0


def test_posicao_com_data_nova_e_quantidade_antiga():
    antes = {"quantity": 100, "date": "2026-12-04T03:00:00Z"}
    a, b = neg("a", "BUY", "2026-12-17", 50, 27), neg("b", "BUY", "2026-12-18", 30, 27)
    inv = {"quantity": 100, "date": "2026-12-18T03:00:00Z", "negociacoes": [a, b]}
    assert carteira.refletida_ate(inv, antes) == "2026-12-04"  # quantidade parada: nada foi refletido
    assert carteira.refletida_ate({**inv, "quantity": 150}, antes) == "2026-12-17"  # só a primeira
    assert carteira.refletida_ate({**inv, "quantity": 180}, antes) == "2026-12-18"
    assert carteira.refletida_ate({**inv, "quantity": 170}, antes) == "2026-12-18"  # sem explicação: vale a posição
    assert carteira.refletida_ate(inv, {}) == "2026-12-18"
    for qtd, ate in ((100, "2026-12-04"), (150, "2026-12-17"), (180, "2026-12-18")):
        assert cotas(raw_negociado(a, b, quantity=qtd, date="2026-12-18T03:00:00Z", _refletida=ate))[0] == 180
    velha = raw_negociado(a, quantity=100, date="2026-12-29T03:00:00Z", _refletida="2026-12-04")
    assert cotas(velha)[0] == 100  # dias demais: a posição da corretora manda


def test_livro_usa_preco_e_data_da_negociacao(tmp_path, monkeypatch):
    from openchris import custos, imposto
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    custos.reconciliar(raw_negociado(), SEM_PENDENTE, date(2026, 12, 5))
    compra = neg("c", "BUY", "2026-12-17", 100, 27)
    dados = raw_negociado(compra)
    op, = custos.reconciliar(dados, SEM_PENDENTE, date(2026, 12, 20))
    assert (op["preco"], op["data"], op["origem"], op["negociacoes"]) == (27, "2026-12-17", "pluggy", ["c"])
    assert custos.precos(custos.carregar())["GPOS11"] == 26 and not custos.avisos(custos.carregar())
    assert dados == raw_negociado(compra)  # o arquivo bruto não muda
    assert custos.reconciliar(dados, SEM_PENDENTE, date(2026, 12, 21)) == []
    chegou = raw_negociado(compra, quantity=200, date="2026-12-19T03:00:00Z")
    assert custos.reconciliar(chegou, SEM_PENDENTE, date(2026, 12, 22)) == []
    # Venda já lançada pela nota não duplica; a seguinte entra com o preço real, sem estimativa
    nota = {"id": "n1", "data": "2026-12-21", "ticker": "GPOS11", "instituicao": "Itaú", "quantidade": 50, "preco": 28, "preco_medio": 26, "custos": 0}
    pluggy.gravar(imposto.arquivo(), [nota])
    v1, v2 = neg("v1", "SELL", "2026-12-21", 50, 28), neg("v2", "SELL", "2026-12-28", 30, 29)
    base = dict(quantity=200, date="2026-12-19T03:00:00Z")
    assert custos.reconciliar(raw_negociado(compra, v1, **base), SEM_PENDENTE, date(2027, 1, 4))[0]["id"] == "n1"
    assert len(imposto.carregar()) == 1
    custos.reconciliar(raw_negociado(compra, v1, v2, **base), SEM_PENDENTE, date(2027, 1, 5))
    nova = imposto.carregar()[-1]
    assert (nova["quantidade"], nova["preco"], nova["data"], nova["estimado"]) == (30, 29, "2026-12-28", False)


def test_ultimos_aportes():
    from openchris import aportes
    dados = raw_negociado(neg("a", "BUY", "2026-12-15", 100, 25), neg("b", "BUY", "2026-12-15", 100, 26),
                          neg("velha", "BUY", "2025-01-10", 10, 20))
    dados["items"][0]["investments"][2]["purchaseDate"] = "2026-06-01T00:00:00Z"
    debito = lambda quando, valor, texto: {"date": f"{quando}T03:00:00Z", "amount": valor, "category": "Investments", "description": texto}  # noqa: E731
    dados["items"][1]["accounts"] = [{"name": "Conta", "type": "BANK", "balance": 0, "transactions": [
        debito("2026-12-17", -5101.6, "OPERACOES B3"), debito("2026-12-18", -700, "OPERACOES B3"),
        debito("2026-12-18", -900, "CONTA REMUNERADA - APLICAÇÃO AUTOMÁTICA"), debito("2026-12-18", -800, "Pagamento de boleto BANCO X"), debito("2026-12-18", 300, "Resgate")]}]
    dados["items"][0]["accounts"] = []
    livro = {"operacoes": [{"id": "x", "tipo": "compra", "ticker": "ITUB4", "instituicao": "Nubank", "qtd": 10, "preco": 40, "data": "2026-12-09"}]}
    lista = aportes.listar(dados, SEM_PENDENTE, livro, date(2026, 12, 20))
    assert [(a["data"].isoformat(), a["ativo"], a["valor"], a["origem"]) for a in lista] == [
        ("2026-12-18", None, 700, "conta"), ("2026-12-15", "GPOS11", 2600, "pluggy"), ("2026-12-15", "GPOS11", 2500, "pluggy"),
        ("2026-12-09", "ITUB4", 400, "livro"), ("2026-06-01", "CDB - NU FINANCEIRA", 5000, "posicao")]
    assert lista[1]["classe"] == carteira.RESERVA
    # Compra pendente com data identifica o débito
    cfg = {**CFG, "compras_pendentes": [{"ticker": "WEGE3", "instituicao": "Itaú", "quantidade": 14, "preco": 50, "qtd_antes": 0, "data": "2026-12-16"}]}
    lista = aportes.listar(dados, cfg, livro, date(2026, 12, 20))
    assert all(a["ativo"] for a in lista) and lista[0]["ativo"] == "WEGE3"
    # Duas compras no mesmo pregão, debitadas em separado
    dados["items"][1]["accounts"][0]["transactions"][0:1] = [debito("2026-12-17", -2501, "OPERACOES B3"), debito("2026-12-18", -2601, "OPERACOES B3")]
    assert all(a["ativo"] for a in aportes.listar(dados, cfg, livro, date(2026, 12, 20)))


def test_falha_nas_negociacoes_mantem_as_anteriores(monkeypatch):
    def paginas(chave, caminho, **_):
        if "/ruim/" in caminho:
            raise RuntimeError("HTTP 500")
        return [{"id": "t", "type": "BUY", "tradeDate": "2026-12-17T00:00:00.000Z", "quantity": 5, "value": 10, "amount": 50}]
    monkeypatch.setattr(pluggy, "paginas", paginas)
    invs = [{"id": i, "status": "ACTIVE", "quantity": 1, "date": "2026-12-04T03:00:00Z"} for i in ("bom", "ruim")]
    invs.append({"id": "antigo", "status": "TOTAL_WITHDRAWAL", "date": "2024-01-01T00:00:00Z"})
    pluggy.buscar_negociacoes("k", invs, {"ruim": {"negociacoes": ["guardada"], "quantity": 1, "date": "2026-12-01"}}, "2025-12-20")
    assert invs[0]["negociacoes"][0]["data"] == "2026-12-17" and invs[1]["negociacoes"] == ["guardada"]
    assert invs[2]["negociacoes"] == []


def test_aportes_no_site_e_no_app(client, tmp_path):
    pluggy.gravar(tmp_path / "pluggy_raw.json", raw_negociado(neg("a", "BUY", date.today().isoformat(), 10, 25)))
    entrar(client)
    pagina = client.get("/movimento").get_data(as_text=True)
    assert "Últimos aportes" in pagina and '<b><span class="din">R$ 250,00</span></b>' in pagina


def test_venda_total_no_dia_da_posicao_parada(tmp_path, monkeypatch):
    from openchris import custos, imposto
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    venda = neg("v", "SELL", "2026-12-04", 100, 24)
    assert cotas(raw_negociado(venda, _mudou=False))[0] == 0
    assert cotas(raw_negociado(venda, _mudou=True))[0] == 100  # eram 200 e a posição já reflete a venda de metade
    assert cotas(raw_negociado(neg("v", "SELL", "2026-12-04", 40, 24), _mudou=False))[0] == 100  # parcial: não dá para saber
    custos.reconciliar(raw_negociado(), SEM_PENDENTE, date(2026, 12, 9))
    for dados in (raw_negociado(venda, _mudou=False), raw_negociado(venda, quantity=0, balance=0, status="TOTAL_WITHDRAWAL")):
        custos.reconciliar(dados, SEM_PENDENTE, date(2026, 12, 22))  # a segunda leitura não repete a venda
        assert [(v["data"], v["preco"], v["quantidade"], v["estimado"]) for v in imposto.carregar()] == [("2026-12-04", 24, 100, False)]


def test_leitura_marca_quantidade_que_mudou(monkeypatch):
    monkeypatch.setattr(pluggy, "paginas", lambda *a, **k: [])
    def marca(qtd, antes):
        inv = {"id": "g", "status": "ACTIVE", "quantity": qtd, "date": "2026-12-04"}
        pluggy.buscar_negociacoes("k", [inv], {"g": antes} if antes else {}, "2026-01-01")
        return inv["_mudou"]
    antes = {"quantity": 16, "date": "2026-12-04"}
    assert (marca(16, antes), marca(8, antes), marca(16, None), marca(16, {**antes, "_mudou": True})) == (False, True, True, True)


def test_conexao_refeita_reconhece_a_mesma_posicao(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCHRIS_STATE", str(tmp_path))
    monkeypatch.setattr(pluggy, "paginas", lambda *a, **k: [])
    pluggy.gravar(pluggy.arquivo_dados(), raw_negociado(_mudou=False, _refletida="2026-12-04"))
    def le(banco, qtd=100):
        inv = {"id": "novo", "type": "EQUITY", "code": "GPOS11", "quantity": qtd, "date": "2026-12-20"}
        pluggy.buscar_negociacoes("k", [inv], pluggy.investimentos_anteriores(), "2026-01-01", {"novo": banco})
        return inv["_mudou"], inv["_refletida"]
    assert le("Itaú") == (False, "2026-12-04")
    assert le("Itaú", 150)[0] and le("Nubank")[0]  # quantidade nova ou outro banco: é outra posição


def test_banco_pelo_conector_direto():
    assert pluggy.instituicao({"connector": {"name": "Itaú"}}, [{"name": "Conta Corrente"}]) == "Itaú"
    assert pluggy.instituicao({"connector": {"name": "MeuPluggy"}}, [{"name": "itau"}]) == "Itaú"


def test_onde_esta_a_reserva():
    r = carteira.RESERVA
    rv = [{"classe": r, "ticker": "GPOS11", "instituicao": "Itaú", "valor": 300.0}, {"classe": "Renda Fixa", "ticker": "NB1011", "instituicao": "Nubank", "valor": 900.0}]
    papel = {"classe": r, "tipo": "CDB", "emissor": "NU FINANCEIRA S.A. - SOCIEDADE DE CREDITO", "nome": "CDB", "instituicao": "Nubank"}
    rf = [{**papel, "saldo": 250.0}, {**papel, "saldo": 150.0}, {**papel, "emissor": "BANCO EXEMPLO S/A", "saldo": 60.0},
          {**papel, "tipo": "TREASURY", "emissor": "", "nome": "Tesouro Selic 2031 (LFT)", "instituicao": "BTG Pactual", "saldo": 40.0}]
    onde = carteira.onde_reserva(rv, rf, 1000)
    assert [(o["nome"], o["valor"], o["papeis"], o["pct"]) for o in onde] == [
        ("CDB Nu Financeira", 400, 2, 0.4), ("GPOS11", 300, 1, 0.3), ("CDB Banco Exemplo", 60, 1, 0.06), ("Tesouro Selic 2031", 40, 1, 0.04)]
    assert sum(o["pct"] for o in carteira.onde_reserva(rv, rf, 400)) == pytest.approx(1)  # acima da meta, o anel fecha


# ---- marcação a mercado ----

@pytest.fixture(autouse=True)
def sem_banco_central(monkeypatch):
    """Nenhum teste consulta os índices na rede."""
    def fora(url):
        raise OSError("sem rede")
    monkeypatch.setattr(marcacao.atualizar, "__defaults__", (fora,))


def series_mm(inicio=date(2026, 1, 1), fim=date(2026, 12, 1), diaria=.0005):
    dias = [inicio + timedelta(days=n) for n in range((fim - inicio).days + 1)]
    uteis = {d.isoformat(): diaria for d in dias if d.weekday() < 5}
    return {"CDI": uteis, "SELIC": dict(uteis), "IPCA": {f"2026-{m:02d}-01": .01 for m in range(1, 11)}}


def titulo(bruto=11200, **campos):
    return {"type": "FIXED_INCOME", "subtype": "TREASURY", "name": "Tesouro Prefixado 2032", "code": "BR1", "status": "ACTIVE",
            "amount": bruto, "balance": bruto - 200, "amountWithdrawal": bruto - 200, "amountOriginal": 10000,
            "purchaseDate": "2026-01-05T03:00:00Z", "date": "2026-12-01T03:00:00Z", "fixedAnnualRate": 11, **campos}


def avaliar(inv, series=None, hoje=date(2026, 12, 2), cotacoes=None, contas=(), **cfg):
    dados = {"items": [{"institution": "BTG", "accounts": list(contas), "investments": [inv]}]}
    cfg = {**CFG, "compras_pendentes": [], **cfg}
    return marcacao.calcular(marcacao.preparar(dados, cfg), cfg, None, cotacoes, series or series_mm(), hoje)


def test_marcacao_rendimento_esperado_de_cada_indice():
    s, de, ate = series_mm(), date(2026, 3, 2), date(2026, 3, 9)  # cinco dias úteis
    assert marcacao.fator({"indice": "CDI", "pct": 110, "fixa": 0}, s, de, ate) == pytest.approx(1.00055 ** 5)
    assert marcacao.fator({"indice": "SELIC", "pct": 100, "fixa": .07}, s, de, ate) == pytest.approx(1.0005 ** 5 * 1.0007 ** (5 / 252))
    assert marcacao.fator({"indice": None, "pct": 0, "fixa": 14.7}, s, de, ate) == pytest.approx(1.147 ** (5 / 252))
    ipca = {"indice": "IPCA", "pct": 100, "fixa": 0}
    assert marcacao.fator(ipca, s, date(2026, 3, 15), date(2026, 6, 15)) == pytest.approx(1.01 ** 3)
    assert marcacao.fator(ipca, s, date(2026, 10, 15), date(2026, 12, 15)) == pytest.approx(1.01 ** 2)  # mês sem IPCA repete o último
    assert marcacao.fator(ipca, s, date(2026, 1, 5), date(2026, 1, 15)) > 1  # antes do dia 15 vale o mês anterior
    # a série acabou em 01/12: os dias seguintes usam a última taxa
    assert marcacao.fator({"indice": "CDI", "pct": 100, "fixa": 0}, s, date(2026, 12, 1), date(2026, 12, 4)) == pytest.approx(1.0005 ** 3)


def test_marcacao_limite_e_pisos():
    esperado = avaliar(titulo())[0]["esperado"]
    justo, quase = (avaliar(titulo(10000 + esperado * k))[0] for k in (1.2001, 1.199))
    assert (justo["situacao"], quase["situacao"]) == ("oportunidade", "acima")
    assert justo["valor_esperado"] == pytest.approx(10000 + esperado) and justo["liquido"] == justo["valor"] - 200
    assert avaliar(titulo(9000))[0]["situacao"] == "abaixo" and justo["referencia"] == "11% a.a."
    novo = titulo(10200, purchaseDate="2026-11-16T03:00:00Z")
    assert avaliar(novo)[0]["situacao"] == "cedo"
    assert avaliar(novo, marcacao={"dias_minimos": 0})[0]["situacao"] == "oportunidade"
    pouco = titulo(10110, purchaseDate="2026-10-27T03:00:00Z", fixedAnnualRate=.5)
    assert avaliar(pouco)[0]["situacao"] == "oportunidade"
    assert avaliar(pouco, marcacao={"ganho_minimo": .02})[0]["situacao"] == "pequeno"


def test_marcacao_so_calcula_o_que_da_para_comparar():
    assert avaliar(titulo(subtype="CDB")) == []  # saldo pela curva
    for campos in ({"couponPayment": {"hasCoupon": True}}, {"purchaseDate": None}, {"fixedAnnualRate": None},
                   {"rateType": "IGPM"}, {"name": "Tesouro IPCA+ com Juros Semestrais 2040"}):
        x = avaliar(titulo(20000, **campos))[0]
        assert (x["situacao"], x["valor_esperado"]) == ("sem_calculo", None) and x["motivo"]
    assert avaliar(titulo(20000, date="2026-11-10T03:00:00Z"))[0]["situacao"] == "antigo"
    assert avaliar(titulo(20000), series_mm(fim=date(2026, 11, 10)))[0]["situacao"] == "antigo"
    assert avaliar(titulo(20000), {"CDI": {}})[0]["situacao"] == "sem_calculo"


def test_marcacao_etf_soma_os_aportes_e_desconta_a_venda():
    def compra(i, tipo, quando, qtd, preco):
        return {"id": i, "tipo": tipo, "data": quando, "quantidade": qtd, "preco": preco, "valor": qtd * preco}
    etf = {"type": "EQUITY", "code": "NB1011", "name": "NB1011", "status": "ACTIVE", "quantity": 100, "value": 11, "balance": 1100,
           "date": "2026-12-01T03:00:00Z", "negociacoes": [compra("a", "BUY", "2026-02-02", 100, 10), compra("b", "BUY", "2026-06-01", 100, 10.5),
                                                          compra("c", "SELL", "2026-08-03", 100, 11)]}
    x = avaliar(etf, cotacoes={"NB1011": {"preco": 12, "hora": "2026-12-02T10:00"}})[0]
    cdi = {"indice": "CDI", "pct": 100, "fixa": 0}
    f = [marcacao.fator(cdi, series_mm(), d, date(2026, 12, 2)) for d in (date(2026, 2, 2), date(2026, 6, 1))]
    assert (x["valor"], x["aplicado"], x["referencia"]) == (1200, 1025, "CDI")
    assert x["valor_esperado"] == pytest.approx(500 * f[0] + 525 * f[1], abs=.02)
    assert avaliar({**etf, "quantity": 101})[0]["aplicado"] == pytest.approx(1035.25)  # uma cota sem compra registrada
    assert avaliar({**etf, "quantity": 150})[0]["situacao"] == "sem_calculo"
    assert avaliar({**etf, "code": "HGLG11", "subtype": "REAL_ESTATE_FUND"}) == []


def test_marcacao_fundo_usa_o_debito_da_conta():
    fundo = {"type": "MUTUAL_FUND", "code": "11.222.333/0001-44", "name": "Fundo Infra", "status": "ACTIVE", "amount": 5100,
             "balance": 5080, "date": "2026-12-01T03:00:00Z"}
    conta = {"type": "BANK", "transactions": [{"date": "2026-10-01T12:00:00Z", "amount": -5000, "category": "Investments",
                                               "description": "AQUISICAO DE COTAS NO FUNDO X"}]}
    classes = {"classe_por_ticker": {"11.222.333/0001-44": "Renda Fixa"}}
    x = avaliar(fundo, contas=[conta], **classes)[0]
    assert (x["valor"], x["aplicado"], x["desde_aporte"]) == (5100, 5000, date(2026, 10, 1))
    assert avaliar(fundo, **classes)[0]["situacao"] == "sem_calculo"


def test_marcacao_um_aviso_por_oportunidade():
    def item(pct, situacao):
        return [{"chave": "A", "pct": pct, "situacao": situacao}]
    dias = [date(2026, 12, d) for d in range(1, 7)]
    a = marcacao.acompanhar(item(.25, "oportunidade"), {}, .2, dias[0])
    a = marcacao.acompanhar(item(.17, "acima"), a, .2, dias[1])          # dentro da folga: segue aberta
    a = marcacao.acompanhar(item(.21, "oportunidade"), a, .2, dias[2])
    assert a == {"A": "2026-12-01"}
    a = marcacao.acompanhar(item(.10, "acima"), a, .2, dias[3])
    assert a == {}
    assert marcacao.acompanhar(item(.30, "oportunidade"), a, .2, dias[4]) == {"A": "2026-12-05"}


def test_marcacao_no_painel_e_sem_o_banco_central(client, tmp_path):
    hoje = datetime.now(pluggy.FUSO).date()
    inv = titulo(10900, purchaseDate=f"{hoje - timedelta(days=120)}T03:00:00Z", date=f"{hoje}T03:00:00Z")
    dados = raw()
    dados["items"][0]["investments"].append(inv)
    pluggy.gravar(pluggy.arquivo_dados(), dados)

    def baixar(url):
        if ".433/" in url:
            return [{"data": "01/01/2026", "valor": "0.5"}]
        return [{"data": f"{hoje - timedelta(days=n):%d/%m/%Y}", "valor": "0.05"} for n in range(400, 0, -1)
                if (hoje - timedelta(days=n)).weekday() < 5]
    marcacao.atualizar(dados, CFG, {}, hoje, baixar)
    x = marcacao.painel(dados, CFG, {}, hoje)["itens"][0]
    assert (x["situacao"], x["aviso_desde"]) == ("oportunidade", hoje)
    marcacao.atualizar(dados, CFG, {}, hoje)  # sem rede: valem os índices guardados
    assert marcacao.painel(dados, CFG, {}, hoje)["itens"][0]["aviso_desde"] == hoje
    entrar(client)
    html = client.get("/").get_data(as_text=True)
    assert "Marcação a mercado" in html and "passou de 20%" in html and "<dt>Esperado</dt>" in html


def test_marcacao_regras_validadas():
    assert carteira.validar_config({**CFG, "marcacao": {"limite": .3}}) is None
    assert "marcacao" in carteira.validar_config({**CFG, "marcacao": {"limite": 0}})
    assert "marcacao" in carteira.validar_config({**CFG, "marcacao": {"outro": 1}})
