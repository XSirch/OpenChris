"""Lista as operações do livro de preço médio e corrige o preço (e a data) de uma delas pelo extrato da B3.

Uso:
    python tools/corrigir_operacao.py --url https://seu-painel --ambiente caminho/ambiente.env
    python tools/corrigir_operacao.py --url https://seu-painel --ambiente caminho/ambiente.env ID PRECO [AAAA-MM-DD]

Sem ID, mostra as operações, com as de preço estimado marcadas. Com ID, grava o preço da nota (e a data do
pregão, se informada) e mostra a lista já corrigida. O token vem como em tools/enviar_carteira.py.
"""
import argparse
import os
import sys
from datetime import date

from enviar_carteira import chamar, token


def preco(texto):
    texto = texto.strip()
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    return float(texto)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default=os.getenv("OPENCHRIS_URL"), help="endereço do painel")
    p.add_argument("--ambiente", help="arquivo .env com OPENCHRIS_APP_TOKEN")
    p.add_argument("id", nargs="?", help="id da operação")
    p.add_argument("preco", nargs="?", type=preco, help="preço unitário da nota")
    p.add_argument("data", nargs="?", type=date.fromisoformat, help="data do pregão (AAAA-MM-DD)")
    args = p.parse_args()
    if not args.url:
        sys.exit("Informe --url (ou OPENCHRIS_URL).")
    base, tk = args.url.rstrip("/"), token(args.ambiente)
    if args.id:
        if args.preco is None:
            sys.exit("Informe o preço da nota.")
        corpo = {"preco": args.preco, **({"data": args.data.isoformat()} if args.data else {})}
        painel = chamar(f"{base}/api/operacoes/{args.id}", tk, corpo)["painel"]
    else:
        painel = chamar(f"{base}/api/painel", tk)["painel"]
    for o in ((painel or {}).get("custos") or {}).get("operacoes", []):
        marca = "  <- a confirmar pela B3" if o["origem"] == "estimado" else ""
        print(f"{o['id']}  {o['data']}  {o['ticker']:<7} {o['instituicao']:<12} {o['tipo']:<6} {o['qtd']:>8g}"
              f"  R$ {o['preco'] or 0:>10.2f}  {o['origem']}{marca}")


if __name__ == "__main__":
    main()
