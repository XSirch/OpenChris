"""Compara o acesso atual à Pluggy com um novo (Pluggy Passport), sem alterar nada no servidor.

    python tools/comparar_acesso.py ATUAL.env NOVO.env

Cada arquivo traz PLUGGY_CLIENT_ID, PLUGGY_CLIENT_SECRET e PLUGGY_ITEM_IDS. Simula a troca numa pasta temporária
e mostra as operações que o livro de preço médio registraria: o esperado é nenhuma. Nunca mostra credenciais.
"""
import json
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from openchris import custos, pluggy  # noqa: E402

NOMES = ("PLUGGY_CLIENT_ID", "PLUGGY_CLIENT_SECRET", "PLUGGY_ITEM_IDS")


def usar(arquivo):
    linhas = (l.strip().partition("=") for l in Path(arquivo).read_text(encoding="utf-8-sig").splitlines())
    valores = {k.strip(): v.strip().strip("\"'") for k, _, v in linhas if k.strip() in NOMES}
    faltam = [n for n in NOMES if not valores.get(n)]
    if faltam:
        sys.exit(f"Preencha em {arquivo}: {', '.join(faltam)}")
    os.environ.update(valores)


def resumo(raw):
    for item in raw["items"]:
        ativos = [i for i in item["investments"] if i.get("status") in (None, "ACTIVE")]
        datas = Counter((i.get("date") or "?")[:10] for i in ativos if i.get("type") in custos.BOLSA)
        print(f"  {item['institution']}: {item['item'].get('status')}, {len(item['accounts'])} contas, "
              f"{sum(len(c['transactions']) for c in item['accounts'])} lançamentos, {len(ativos)} investimentos "
              f"(R$ {sum(i.get('balance') or 0 for i in ativos):.2f}), "
              f"{sum(len(i.get('negociacoes') or []) for i in ativos)} negociações; posição da bolsa em {dict(datas)}")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    cfg = json.loads((RAIZ / "openchris" / "carteira.local.json").read_text(encoding="utf-8"))
    hoje = datetime.now(pluggy.FUSO).date()
    with tempfile.TemporaryDirectory() as pasta:
        os.environ["OPENCHRIS_STATE"] = pasta
        lidos = []
        for nome, arquivo in zip(("ATUAL", "NOVO"), sys.argv[1:]):
            usar(arquivo)
            raw = pluggy.buscar()
            if not lidos:  # como no servidor, que já conhece estas posições de leituras anteriores
                for item in raw["items"]:
                    for inv in item["investments"]:
                        inv["_mudou"] = False
            pluggy.gravar(pluggy.arquivo_dados(), raw)
            operacoes = custos.reconciliar(raw, cfg, hoje)
            lidos.append(custos.quantidades(raw))
            print(nome)
            resumo(raw)
        atual, novo = lidos
        diferentes = [k for k in sorted(set(atual) | set(novo)) if atual.get(k, [0])[0] != novo.get(k, [0])[0]]
        print("Quantidades diferentes:", [(k, atual.get(k, [0])[0], novo.get(k, [0])[0]) for k in diferentes] or "nenhuma")
        print("Operações que a troca registraria:",
              [(o["data"], o["ticker"], o["tipo"], o["qtd"], o["preco"]) for o in operacoes] or "nenhuma")


if __name__ == "__main__":
    main()
