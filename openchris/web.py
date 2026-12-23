import copy
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
from collections import OrderedDict, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock

from markupsafe import Markup
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import acoes, aportes, carteira, comparativo, cotacoes, custos, imposto, marcacao, pluggy
from .aporte import calcular as calcular_aporte

VERSAO = "painel-25"
TICKER = re.compile(r"[A-Z]{4}\d{1,2}")
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
ABAS = {"visao": ("/", "Visão geral"), "posicoes": ("/posicoes", "Posições"), "movimento": ("/movimento", "Movimento"),
        "imposto": ("/imposto", "Imposto"), "acoes": ("/acoes", "Ações")}
# Uma cor por classe, a mesma do app Android (ui/Tema.kt) e do site
CORES = {"Renda Fixa": "#4d8dff", "Ações Nacionais": "#ff8a4c", "Fundos Imobiliários": "#2ed3a0",
         "Ações Internacionais": "#ffc53d", "Renda Fixa Internacional": "#ff6fb5", "REITs": "#7be07b",
         "Criptomoedas": "#e879f9", carteira.RESERVA: "#8b7cff", carteira.CONTAS: "#6b7280",
         "Pós (Selic/CDI)": "#4d8dff", "IPCA+": "#ffb347", "Prefixado": "#c084fc"}
COR_PADRAO = "#6b7280"
CATEGORIAS = {
    "Accomodation": "Hospedagem", "Bookstore": "Livraria", "Car rental": "Aluguel de carro", "Clothing": "Vestuário",
    "Credit card payment": "Pagamento de fatura", "Dentist": "Dentista", "Digital services": "Serviços digitais",
    "Eating out": "Restaurantes", "Electricity": "Energia elétrica", "Fixed income": "Renda fixa",
    "Food delivery": "Delivery", "Gas stations": "Combustível", "Groceries": "Mercado", "Housing": "Moradia",
    "Income": "Receitas", "Insurance": "Seguros", "Investments": "Investimentos", "Kids and toys": "Crianças",
    "Mutual funds": "Fundos", "Online shopping": "Compras online", "Pharmacy": "Farmácia",
    "Proceeds interests and dividends": "Proventos e liquidações", "Real estate financing": "Financiamento imobiliário",
    "Rent": "Aluguel", "Salary": "Salário", "Same person transfer": "Transferência própria", "School": "Escola",
    "Services": "Serviços", "Shopping": "Compras", "Sports goods": "Artigos esportivos",
    "Tax on financial operations": "IOF", "Taxi and ride-hailing": "Táxi e apps", "Transfer - Bank Slip": "Boletos",
    "Transfer - PIX": "Pix", "Transfers": "Transferências", "Transportation": "Transporte",
    "Variable income": "Renda variável", "Water": "Água", "Healthcare": "Saúde", "Travel": "Viagem",
    "Entertainment": "Lazer", "Education": "Educação", "Taxes": "Impostos", "Telecommunications": "Telefonia",
    "Health": "Saúde", "Leisure": "Lazer", "Bank fees": "Tarifas bancárias", "Loans": "Empréstimos",
}


def session_key():
    if os.getenv("SESSION_SECRET"):
        return os.environ["SESSION_SECRET"]
    path = Path(os.getenv("OPENCHRIS_STATE", "instance")) / "session.key"
    path.parent.mkdir(exist_ok=True, parents=True)
    if not path.exists():
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as handle:
                handle.write(secrets.token_hex(48))
        except FileExistsError:
            pass
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32:
        raise RuntimeError("O segredo da sessão está incompleto.")
    return key


def brl(valor, sinal=False):
    if valor is None:
        return "—"
    texto = f"{abs(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    prefixo = "−" if valor < -0.004 else "+" if sinal and valor > 0.004 else ""
    return f"{prefixo}R$ {texto}"


def din(valor, sinal=False):
    """Valor em reais que o botão "ocultar valores" esconde."""
    return Markup('<span class="din">%s</span>') % brl(valor, sinal)


def pct(valor, casas=1, sinal=False):
    if valor is None:
        return "—"
    texto = f"{abs(valor) * 100:.{casas}f}".replace(".", ",")
    prefixo = "−" if valor < 0 and float(texto.replace(",", ".")) else "+" if sinal and valor > 0 else ""
    return f"{prefixo}{texto}%"


def numero(valor, casas=2):
    if valor is None:
        return "—"
    texto = f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return texto.rstrip("0").rstrip(",") if casas and "," in texto else texto


def data(valor, formato="%d/%m/%Y"):
    return valor.strftime(formato) if valor else "—"


def mes(chave):
    return f"{MESES[int(chave[5:7]) - 1]}/{chave[2:4]}"


def tom(valor):
    return "" if not valor or abs(valor) < 0.0005 else "ganho" if valor > 0 else "perda"


def categoria(nome):
    return CATEGORIAS.get(nome, nome)


def cor(nome):
    return CORES.get(nome, COR_PADRAO)


def variacao(p, historico):
    """Diferença do patrimônio para o ponto anterior do histórico."""
    hoje = p["atualizado_em"].date().isoformat()
    anteriores = [h for h in historico if h["data"] < hoje]
    if not anteriores:
        return None
    base = anteriores[-1]
    return {"valor": p["patrimonio"] - base["patrimonio"], "desde": datetime.fromisoformat(base["data"]),
            "pct": p["patrimonio"] / base["patrimonio"] - 1 if base["patrimonio"] else None}


def graficos(p, historico):
    """Dados que o graficos.js usa para montar os gráficos da página."""
    series = [c["nome"] for c in p["classes"] if c["valor"] > 0] + [carteira.RESERVA, carteira.CONTAS]
    pontos = []
    for h in historico:
        valores = {**h.get("classes", {}), carteira.RESERVA: h.get("reserva", 0), carteira.CONTAS: h.get("contas", 0)}
        pontos.append({"data": h["data"], "total": h["patrimonio"], "valores": [valores.get(s, 0) for s in series]})
    lucros = defaultdict(float)
    for a in p["rv"]:
        if a["lucro"] is not None:
            lucros[a["ticker"]] += a["lucro"]
    classes_inst = [c["nome"] for c in p["classes"] if c["valor"] > 0] + [carteira.RESERVA]
    g = p["gastos"]
    return {
        "cores": CORES,
        "composicao": p["composicao"],
        "patrimonio": p["patrimonio"],
        "reserva": {"pct": p["reserva"]["pct"], "valor": p["reserva"]["valor"], "meta": p["reserva"]["meta"]},
        "historico": {"series": series, "pontos": pontos},
        "instituicoes": {"nomes": [i["nome"] for i in p["instituicoes"]], "classes": classes_inst,
                         "valores": [[i["partes"].get(c, 0) for i in p["instituicoes"]] for c in classes_inst]},
        "rv": [{"ticker": a["ticker"], "instituicao": a["instituicao"], "valor": a["valor"], "classe": a["classe"],
                "rentab": a["rentab"], "lucro": a["lucro"]} for a in p["rv"]],
        "lucros": sorted(({"ticker": t, "lucro": v} for t, v in lucros.items()), key=lambda x: x["lucro"]),
        "vencimentos": p["vencimentos"],
        "emissores": [{"nome": e["nome"].split(" - ")[0].title(), "valor": e["valor"], "pct": e["pct"]}
                      for e in p["emissores"]],
        "gastos": {"meses": [mes(m) for m in g["meses"]], "consumo": g["consumo"],
                   "parcial": bool(g["meses"]) and g["meses"][-1] == p["atualizado_em"].strftime("%Y-%m")},
        "fluxo": {**p["fluxo"], "meses": [mes(m) for m in p["fluxo"]["meses"]]},
    }


def graficos_ir(r):
    """Dados dos gráficos do relatório anual do imposto."""
    if not r:
        return {}
    return {"ir": {
        "meses": [l["nome"][:3] for l in r["quadros"][0]["meses"]],
        "grupos": [{"chave": q["chave"], "nome": q["nome"],
                    "resultado": [None if l["futuro"] else round(l["resultado"], 2) for l in q["meses"]],
                    "imposto": [round(l["imposto"], 2) for l in q["meses"]]} for q in r["quadros"] if q["movimento"]],
        "saldo": [None if l[0]["futuro"] else round(sum(x["saldo"] for x in l), 2)
                  for l in zip(*(q["meses"] for q in r["quadros"]))],
        "bens": [{"t": b["ticker"], "tipo": b["tipo"], "rotulo": b["rotulo"], "custo": round(b["custo"], 2),
                  "anterior": None if b["anterior"] is None else round(b["anterior"], 2)} for b in r["bens"]],
    }}


def planilha_ir(r):
    """CSV com ponto e vírgula e vírgula decimal, que o Excel em português abre direto."""
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    v = lambda x: "" if x is None else f"{x:.2f}".replace(".", ",")  # noqa: E731
    ano = r["ano"]
    w.writerow([f"OpenChris - Imposto de renda, ano-calendário {ano}", f"posição até {r['ate']:%d/%m/%Y}"])
    w.writerow(["Rascunho para preencher a declaração; confira com os informes das corretoras."])
    w.writerow([])
    w.writerow(["RENDA VARIÁVEL"])
    w.writerow(["Grupo", "Mês", "Vendas", "Resultado", "Lucro isento", "Prejuízo compensado", "Imposto devido", "Prejuízo a compensar"])
    for q in r["quadros"]:
        w.writerow([q["nome"], f"Saldo de {ano - 1}", "", "", "", "", "", v(q["saldo_inicial"])])
        for l in q["meses"]:
            if not l["futuro"]:
                w.writerow([q["nome"], l["nome"], v(l["vendas"]), v(l["resultado"]), v(l["isento"]), v(l["compensado"]), v(l["imposto"]), v(l["saldo"])])
        w.writerow([q["nome"], f"Total de {ano}", v(q["vendas"]), v(q["resultado"]), v(q["isento"]), v(q["compensado"]), v(q["imposto"]), v(q["saldo_final"])])
    w.writerow([])
    w.writerow(["BENS E DIREITOS"])
    w.writerow(["Grupo", "Código", "Ativo", "Tipo", "Quantidade", "Preço médio", "Discriminação", f"Situação em 31/12/{ano - 1}",
                f"Situação em {'31/12/' + str(ano) if r['fechado'] else format(r['ate'], '%d/%m/%Y')}"])
    for b in r["bens"]:
        w.writerow([b["grupo"], b["codigo"], b["ticker"], b["rotulo"], f"{b['qtd']:g}".replace(".", ","), v(b["pm"]),
                    b["discriminacao"], v(b["anterior"]), v(b["custo"])])
    w.writerow([])
    w.writerow([f"VENDAS DE {ano}"])
    w.writerow(["Data", "Ativo", "Instituição", "Quantidade", "Preço", "Preço médio", "Custos", "Valor", "Resultado", "Observação"])
    for x in sorted(r["vendas"], key=lambda x: x["data"]):
        w.writerow([f"{x['data']:%d/%m/%Y}", x["ticker"], x["instituicao"], f"{x['quantidade'] or 0:g}".replace(".", ","), v(x["preco"]),
                    v(x["preco_medio"]), v(x["custos"]), v(x["valor"]), v(x["resultado"]), "preço estimado" if x["estimado"] else ""])
    return saida.getvalue()


def graficos_acoes(e, comp=None):
    """Dados dos gráficos da aba Ações."""
    if not e:
        return {}
    pesos = {l["ticker"]: l["peso"] for l in e["linhas"]}
    extra = {"comparativo": {**comp, "pesos": pesos}} if comp and comp.get("datas") else {}
    classe = e["valor_classe"] or 0
    fora = [{"t": s["ticker"], "nome": s["nome"], "alvo": 0.0, "hoje": s["valor"] / classe if classe else 0.0}
            for s in e["saindo"]]  # ações que você tem fora da carteira-alvo: peso alvo zero
    return {**extra, "acoes": {
        "aderencia": e["aderencia"], "aderencia_depois": e["aderencia_depois"],
        "pesos": [{"t": l["ticker"], "nome": l["emissor"], "alvo": l["peso"], "hoje": l["peso_atual"]} for l in e["linhas"]] + fora,
        "compras": [{"t": c["ticker"], "valor": c["valor"]} for c in e["compras"]],
        "saindo": [{"t": s["ticker"], "nome": s["nome"], "preco_pm": s["progresso_preco"], "prazo": s["progresso_prazo"],
                    "falta": s["falta"], "situacao": s["situacao"], "limite": s["limite"].strftime("%d/%m/%Y")}
                   for s in e["saindo"]],
    }}


def decimal_br(texto, campo, obrigatorio=True):
    """Aceita 1.234,56, 1234,56 e 1234.56."""
    texto = str(texto if texto is not None else "").strip().replace("R$", "").replace(" ", "")
    if not texto:
        if obrigatorio:
            raise ValueError(f"Informe {campo}.")
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        valor = float(texto)
    except ValueError:
        raise ValueError(f"{campo.capitalize()} não é um número.") from None
    if valor < 0 or valor != valor or valor == float("inf"):
        raise ValueError(f"{campo.capitalize()} não pode ser negativo.")
    return valor


def para_json(valor):
    """Datas em ISO e tuplas em listas, para o app Android."""
    if isinstance(valor, dict):
        return {str(k): para_json(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [para_json(v) for v in valor]
    if isinstance(valor, (date, datetime)):
        return valor.isoformat()
    return valor


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=session_key(), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "1") == "1",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30))
    if config:
        app.config.update(config)
    password = app.config.get("OWNER_PASSWORD") or os.getenv("OPENCHRIS_PASSWORD", "")
    if len(password) < 12:
        raise RuntimeError("Defina OPENCHRIS_PASSWORD com pelo menos 12 caracteres.")
    password_hash = generate_password_hash(password)
    auth_epoch = hmac.new(app.secret_key.encode(), password.encode(), hashlib.sha256).hexdigest()
    app_token = app.config.get("APP_TOKEN") or os.getenv("OPENCHRIS_APP_TOKEN", "")
    app_token = app_token if len(app_token) >= 32 else ""  # token curto ou ausente desliga a API do app
    failures = OrderedDict()
    login_lock = Lock()
    app.jinja_env.filters.update(brl=brl, pct=pct, numero=numero, data=data, mes=mes, tom=tom,
                                 categoria=categoria, cor=cor, din=din)
    app.jinja_env.globals.update(versao=VERSAO, abas=ABAS)
    cache = {}

    def painel():
        """Recalcula só quando os dados da Pluggy ou o carteira.json mudam."""
        arquivo = pluggy.arquivo_dados()
        if not arquivo.exists():
            return None
        local = pluggy.pasta() / "carteira.json"
        if not custos.arquivo().exists():  # primeira vez: a base do preço médio é a carteira de hoje
            custos.reconciliar(json.loads(arquivo.read_text(encoding="utf-8")), carteira.carregar_config(),
                               datetime.now(pluggy.FUSO).date())
        try:
            cotacoes.completar(set(acoes.lista(carteira.carregar_config())))  # ações do alvo que você ainda não tem
        except Exception:
            app.logger.exception("cotacoes_acoes_falharam")
        estado = [arquivo, local, cotacoes.arquivo(), imposto.arquivo(), custos.arquivo(), marcacao.arquivo()]
        marca = tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in estado) + (datetime.now(pluggy.FUSO).date(),)
        if cache.get("marca") != marca:
            raw, cfg = json.loads(arquivo.read_text(encoding="utf-8")), carteira.carregar_config()
            livro = custos.carregar()
            cfg = custos.sem_pendentes_liquidadas(cfg, livro)
            p = carteira.montar(raw, cfg, marca[-1], cotacoes.carregar(), custos.precos(livro))
            p["custos"] = custos.resumo(livro)
            p["aportes"] = aportes.listar(raw, cfg, livro, marca[-1])
            p["avisos"] = p["avisos"] + custos.avisos(livro)
            p["imposto"] = imposto.calcular(imposto.carregar(), cfg, raw, marca[-1])
            try:
                p["marcacao"] = marcacao.painel(raw, cfg, cotacoes.carregar(), marca[-1])
            except Exception:  # o card some, o resto do painel continua
                app.logger.exception("marcacao_falhou")
                p["marcacao"] = None
            p["acoes"] = plano_acoes(p, cfg, marca[-1])
            if p["acoes"]:
                p["avisos"] = p["avisos"] + p["acoes"]["avisos"]
            cache.update(marca=marca, painel=p, cfg=cfg)
        return cache["painel"]

    def plano_acoes(p, cfg, hoje, aporte=0.0):
        vendas = list(cfg.get("ir", {}).get("vendas", [])) + imposto.carregar()
        return acoes.calcular(p, cfg, hoje, aporte, cotacoes=cotacoes.carregar(), vendas=vendas)

    def pagina(aba, dados_extra=None, modelo=None, **extra):
        p, historico = painel(), pluggy.historico()
        agora = datetime.now(pluggy.FUSO)
        return render_template(f"{modelo or aba}.html" if p else "vazio.html", aba=aba, p=p, status=pluggy.status(), **extra,
                               csrf_token=session["csrf"], configurada=pluggy.configurada(),
                               proxima=pluggy.ultima_marca(agora) + timedelta(days=1),
                               pregao=cotacoes.no_pregao(agora),
                               variacao=variacao(p, historico) if p else None,
                               dados={**graficos(p, historico), **(dados_extra or {})} if p else None)

    @app.before_request
    def guard():
        if request.endpoint in ("static", "health") or request.endpoint is None:
            return
        if request.endpoint.startswith("api_"):
            if not app_token:
                abort(404)
            enviado = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(enviado.encode(), app_token.encode()):
                return jsonify(erro="Token inválido."), 401
            return
        if request.endpoint != "login" and session.get("owner") != auth_epoch:
            return redirect(url_for("login"))
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            token = request.form.get("csrf_token", "")
            if not hmac.compare_digest(token.encode(), session["csrf"].encode()):
                abort(403)

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/readyz")
    def health():
        return jsonify(status="ok")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            address = request.remote_addr or ""
            now = time.monotonic()
            with login_lock:
                count, start = failures.get(address, (0, now))
                if now - start >= 300:
                    count, start = 0, now
                if count >= 8:
                    return render_template("login.html", csrf_token=session["csrf"],
                                           error="Muitas tentativas. Aguarde cinco minutos."), 429
                failures[address] = (count + 1, start)
                failures.move_to_end(address)
                if len(failures) > 4096:
                    failures.popitem(last=False)
            if check_password_hash(password_hash, request.form.get("password", "")):
                with login_lock:
                    failures.pop(address, None)
                session.clear()
                session.update(owner=auth_epoch, csrf=secrets.token_urlsafe(32))
                session.permanent = True
                return redirect("/")
            error = "Senha incorreta."
        return render_template("login.html", csrf_token=session["csrf"], error=error), 401 if error else 200

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), code=303)

    @app.post("/atualizar")
    def atualizar():
        pluggy.atualizar()
        cotacoes.atualizar()
        return redirect("/", code=303)

    def resposta_api():
        """O app manda If-None-Match: sem mudança desde a última busca, a resposta é um 304 vazio."""
        p, historico = painel(), pluggy.historico()
        agora = datetime.now(pluggy.FUSO)
        cfg = carteira.carregar_config()
        ano = None
        if p and p.get("acoes"):
            try:
                comp = comparativo.garantir(acoes.lista(cfg), acoes.referencia(cfg))
                ano = comparativo.no_ano(comp, {l["ticker"]: l["peso"] for l in p["acoes"]["linhas"]})
            except Exception:
                app.logger.exception("comparativo_falhou")
        corpo = para_json({
            "comparativo": ano,
            "versao": VERSAO, "pregao": cotacoes.no_pregao(agora), "status": pluggy.status(),
            "proxima": pluggy.ultima_marca(agora) + timedelta(days=1), "configurada": pluggy.configurada(),
            "painel": {**p, "espelho": p["acoes"]} if p else p,  # "espelho": nome antigo, para o app já instalado
            "variacao": variacao(p, historico) if p else None, "historico": historico,
            "cores": CORES, "categorias": CATEGORIAS, "internas": cfg.get("categorias_internas", []),
        })
        etag = hashlib.sha256(json.dumps(corpo, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
        if request.method == "GET" and request.if_none_match.contains(etag):
            resposta = app.response_class(status=304)
        else:
            resposta = jsonify({**corpo, "agora": para_json(agora)})
        resposta.set_etag(etag)
        return resposta

    @app.get("/api/painel")
    def api_painel():
        return resposta_api()

    @app.post("/api/atualizar")
    def api_atualizar():
        erro = pluggy.atualizar()
        cotacoes.atualizar()
        return resposta_api() if not erro else (jsonify(erro=erro), 502)

    @app.post("/api/vendas/<ident>/remover")
    def api_vendas_remover(ident):
        imposto.remover(ident)
        return resposta_api()

    @app.get("/api/aporte")
    def api_aporte():
        """Divisão de um aporte pela carteira inteira: reserva, classes, indexadores e compras de ações."""
        p = painel()
        if not p:
            return jsonify(erro="Ainda não há dados da carteira."), 409
        try:
            valor = decimal_br(request.args.get("valor"), "o valor do aporte")
        except ValueError as e:
            return jsonify(erro=str(e)), 400
        return jsonify(aporte=para_json(plano_aporte(p, cache["cfg"], valor)))

    @app.post("/api/operacoes/<ident>")
    def api_operacoes_corrigir(ident):
        """Corrige o preço (e a data) de uma operação do livro de preço médio pelo extrato da B3."""
        corpo = request.get_json(silent=True) or {}
        try:
            preco = float(corpo["preco"])
            quando = date.fromisoformat(corpo["data"]) if corpo.get("data") else None
        except (KeyError, TypeError, ValueError):
            return jsonify(erro="Envie preco (número) e, se quiser, data (AAAA-MM-DD)."), 400
        if preco < 0:
            return jsonify(erro="O preço não pode ser negativo."), 400
        if not custos.corrigir(ident, preco, quando):
            return jsonify(erro="Operação não encontrada."), 404
        return resposta_api()

    @app.get("/api/acoes")
    @app.get("/api/espelho", endpoint="api_espelho")  # nome antigo, para o app já instalado
    def api_acoes():
        """Plano da aba Ações para um aporte informado no app (o painel traz o plano sem aporte)."""
        p = painel()
        if not p:
            return jsonify(erro="Ainda não há dados da carteira."), 409
        try:
            aporte = decimal_br(request.args.get("aporte"), "o aporte", obrigatorio=False) or 0.0
        except ValueError as e:
            return jsonify(erro=str(e)), 400
        plano = para_json(plano_acoes(p, cache["cfg"], datetime.now(pluggy.FUSO).date(), aporte))
        return jsonify(acoes=plano, espelho=plano)

    @app.get("/api/carteira")
    def api_carteira():
        """A carteira em uso e de onde ela veio (para tools/enviar_carteira.py comparar antes de enviar)."""
        return jsonify(carteira=carteira.carregar_config(), origem=para_json(carteira.origem_config()))

    @app.post("/api/carteira")
    def api_carteira_salvar():
        """Substitui a carteira inteira pelo JSON enviado, sem novo deploy."""
        cfg = request.get_json(silent=True)
        erro = carteira.salvar_config(cfg)
        if erro:
            return jsonify(erro=erro), 400
        return jsonify(ok=True, origem=para_json(carteira.origem_config()))

    def ler_alvo(texto):
        """'ITUB4 11 15%' por linha -> ([tickers], {ticker: nota}, {ticker: peso em %}); a nota e o peso são
        opcionais. Levanta ValueError com a linha errada."""
        ativos, notas, pesos = [], {}, {}
        for n, linha in enumerate(texto.splitlines(), 1):
            partes = re.sub(r"\s+%", "%", linha.replace(";", " ").replace(",", ".")).split()
            if not partes:
                continue
            tk = partes[0].upper()
            if not TICKER.fullmatch(tk):
                raise ValueError(f"Linha {n}: “{partes[0]}” não parece um ticker da B3.")
            if tk in ativos:
                raise ValueError(f"Linha {n}: {tk} aparece duas vezes.")
            ativos.append(tk)
            for parte in partes[1:]:
                peso = parte.endswith("%")
                if tk in (pesos if peso else notas):
                    raise ValueError(f"Linha {n}: use “{tk} nota peso%”, por exemplo “{tk} 11 15%”.")
                try:
                    valor = float(parte.rstrip("%"))
                except ValueError:
                    raise ValueError(f"Linha {n}: {'o peso' if peso else 'a nota'} de {tk} não é um número.") from None
                (pesos if peso else notas)[tk] = int(valor) if valor.is_integer() else valor
        return ativos, notas, pesos

    @app.get("/acoes/carteira")
    def carteira_alvo():
        cfg = carteira.carregar_config()
        bloco = cfg.get("acoes") or {}
        notas = cfg.get("notas_auvp") or {}
        pesos = acoes.pesos_fixos(cfg)
        alvo = "\n".join(" ".join([t] + ([f"{notas[t]:g}"] if t in notas else []) + ([f"{pesos[t]:g}%"] if t in pesos else []))
                         for t in bloco.get("ativos", []))
        return pagina("acoes", modelo="carteira_alvo", alvo=alvo, vender="\n".join(bloco.get("vender", [])),
                      origem=carteira.origem_config(), versoes=len(carteira.versoes_config()),
                      erro=session.pop("erro_carteira", None), salvo=session.pop("carteira_salva", None),
                      referencia=acoes.referencia(cfg))

    @app.post("/acoes/carteira")
    def carteira_alvo_salvar():
        cfg = copy.deepcopy(carteira.carregar_config())
        bloco = cfg.setdefault("acoes", {})
        try:
            ativos, notas, pesos = ler_alvo(request.form.get("alvo", ""))
            vender = ler_alvo(request.form.get("vender", ""))[0]
            if not ativos:
                raise ValueError("A carteira-alvo precisa de pelo menos uma ação.")
            novos = [t for t in ativos if t not in bloco.get("ativos", [])]
            sem_cotacao = [t for t in novos if not cotacoes.cotar(t)]
            if sem_cotacao:
                raise ValueError(f"Sem cotação na B3: {', '.join(sem_cotacao)}. Confira o ticker.")
        except ValueError as e:
            session["erro_carteira"] = str(e)
            return redirect(url_for("carteira_alvo"), code=303)
        hoje = datetime.now(pluggy.FUSO).date().isoformat()
        if ativos != bloco.get("ativos"):
            bloco["ativado_em"] = hoje
        bloco["ativos"], bloco["vender"], bloco["pesos"] = ativos, vender, pesos
        antigas = cfg.get("notas_auvp") or {}
        if any(antigas.get(t) != n for t, n in notas.items()):
            cfg["notas_auvp_data"] = hoje
        cfg["notas_auvp"] = {**antigas, **notas}
        erro = carteira.salvar_config(cfg)
        session["erro_carteira" if erro else "carteira_salva"] = erro or "Carteira-alvo salva."
        return redirect(url_for("carteira_alvo") if erro else url_for("acoes_pagina"), code=303)

    @app.post("/acoes/carteira/desfazer")
    def carteira_alvo_desfazer():
        erro = carteira.desfazer_config()
        session["erro_carteira" if erro else "carteira_salva"] = erro or "Voltei para a versão anterior."
        return redirect(url_for("carteira_alvo"), code=303)

    def plano_aporte(p, cfg, valor):
        """Divisão do aporte pela carteira inteira; a parte de Ações Nacionais vira as compras da aba Ações."""
        plano = calcular_aporte(p, cfg, valor)
        parte = next((c["aporte"] for c in plano["classes"] if c["nome"] == acoes.CLASSE), 0.0) if plano else 0.0
        if parte:
            e = plano_acoes(p, cfg, datetime.now(pluggy.FUSO).date(), parte)
            if e:
                plano["acoes"] = {k: e[k] for k in ("compras", "vender", "dinheiro", "sobra", "recursos_vendas",
                                                    "sem_cotacao", "corretora")} | {"aporte": parte}
        return plano

    @app.get("/")
    def index():
        p, erro, valor = painel(), None, 0.0
        try:
            valor = decimal_br(request.args.get("aporte"), "o aporte", obrigatorio=False) or 0.0
        except ValueError as e:
            erro = str(e)
        plano = plano_aporte(p, cache.get("cfg") or {}, valor) if p and valor else None
        return pagina("visao", aporte=valor, plano_aporte=plano, erro_aporte=erro)

    @app.get("/posicoes")
    def posicoes():
        return pagina("posicoes")

    @app.get("/movimento")
    def movimento():
        return pagina("movimento")

    @app.get("/imposto")
    def imposto_pagina():
        return pagina("imposto")

    def relatorio_anual():
        """(relatório do ano pedido, anos disponíveis); o ano fora da lista vira o atual."""
        p, hoje = painel(), datetime.now(pluggy.FUSO).date()
        if not p:
            return None, []
        livro = custos.carregar()
        lista = imposto.anos(p["imposto"], livro, hoje)
        try:
            ano = int(request.args.get("ano") or hoje.year)
        except ValueError:
            ano = hoje.year
        ano = ano if ano in lista else lista[0]
        raw = json.loads(pluggy.arquivo_dados().read_text(encoding="utf-8"))
        return imposto.anual(p["imposto"], livro, raw, cache["cfg"], ano, hoje), lista

    @app.get("/imposto/ano")
    def imposto_ano():
        r, lista = relatorio_anual()
        return pagina("imposto", modelo="declaracao", dados_extra=graficos_ir(r), r=r, anos=lista,
                      nomes=painel()["imposto"]["nomes"] if r else {})

    @app.get("/imposto/ano.csv")
    def imposto_ano_csv():
        r, _ = relatorio_anual()
        if not r:
            abort(404)
        return Response("\ufeff" + planilha_ir(r), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="openchris-ir-{r["ano"]}.csv"',
                                 "Cache-Control": "no-store"})

    @app.get("/acoes")
    def acoes_pagina():
        p, erro, aporte = painel(), None, 0.0
        try:
            aporte = decimal_br(request.args.get("aporte"), "o aporte", obrigatorio=False) or 0.0
        except ValueError as e:
            erro = str(e)
        cfg = cache.get("cfg") or {}
        plano = plano_acoes(p, cfg, datetime.now(pluggy.FUSO).date(), aporte) if p else None
        comp = None
        if plano:
            try:
                comp = comparativo.garantir(acoes.lista(cfg), acoes.referencia(cfg))
            except Exception:
                app.logger.exception("comparativo_falhou")
        return pagina("acoes", dados_extra=graficos_acoes(plano, comp), plano=plano, erro=erro, aporte=aporte,
                      comparativo=comp, referencia=acoes.referencia(cfg), salvo=session.pop("carteira_salva", None))

    @app.get("/espelho")
    def espelho_antigo():
        """Endereço antigo da aba Ações."""
        return redirect(url_for("acoes_pagina", **request.args), code=301)

    @app.post("/imposto/vendas/<ident>/remover")
    def imposto_remover(ident):
        imposto.remover(ident)
        return redirect(url_for("imposto_pagina") + "#vendas", code=303)

    return app
