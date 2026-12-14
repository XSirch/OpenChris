"""Envia openchris/carteira.local.json ao servidor, sem mexer no EasyPanel nem fazer deploy.

Uso:
    python tools/enviar_carteira.py --url https://seu-painel [--ambiente caminho/ambiente.env] [--forcar]
    python tools/enviar_carteira.py --url https://seu-painel --baixar

O token do app vem de OPENCHRIS_APP_TOKEN ou da linha OPENCHRIS_APP_TOKEN=... do arquivo --ambiente
(ou da variável OPENCHRIS_AMBIENTE). O token nunca é mostrado.

Antes de enviar, compara com a carteira do servidor. Se ela foi salva pelo site depois da última mudança
do arquivo local e é diferente, não envia (as mudanças do site se perderiam): use --baixar para trazer a
do servidor para o arquivo local, ou --forcar para sobrescrever.
--baixar grava a carteira do servidor em carteira.local.json (o arquivo antigo vira .bak).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

LOCAL = Path(__file__).resolve().parent.parent / "openchris" / "carteira.local.json"


def token(ambiente):
    if os.getenv("OPENCHRIS_APP_TOKEN"):
        return os.environ["OPENCHRIS_APP_TOKEN"].strip()
    caminho = ambiente or os.getenv("OPENCHRIS_AMBIENTE")
    if caminho and Path(caminho).exists():
        for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
            if linha.startswith("OPENCHRIS_APP_TOKEN="):
                return linha.split("=", 1)[1].strip()
    sys.exit("Sem token: defina OPENCHRIS_APP_TOKEN ou passe --ambiente com o arquivo de variáveis.")


def chamar(url, tk, corpo=None):
    dados = json.dumps(corpo, ensure_ascii=False).encode() if corpo is not None else None
    pedido = urllib.request.Request(url, data=dados, method="POST" if dados else "GET",
                                    headers={"Authorization": f"Bearer {tk}", "Content-Type": "application/json",
                                             "User-Agent": "openchris-tools"})
    try:
        with urllib.request.urlopen(pedido, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("erro")
        except ValueError:
            msg = None
        sys.exit(f"O servidor recusou ({e.code}): {msg or e.reason}")


def resumo(antes, depois):
    linhas = []
    a, d = (antes.get("acoes") or {}).get("ativos", []), (depois.get("acoes") or {}).get("ativos", [])
    if a != d:
        sai, entra = [t for t in a if t not in d], [t for t in d if t not in a]
        linhas.append(f"carteira-alvo: entra {', '.join(entra) or '—'}; sai {', '.join(sai) or '—'}")
    pa, pd = (antes.get("acoes") or {}).get("pesos") or {}, (depois.get("acoes") or {}).get("pesos") or {}
    if pa != pd:
        linhas.append("pesos: " + (", ".join(f"{t} {v:g}%" for t, v in pd.items()) or "voltam a vir da nota AUVP"))
    na, nd = antes.get("notas_auvp") or {}, depois.get("notas_auvp") or {}
    notas = [f"{t} {na.get(t)}→{nd.get(t)}" for t in sorted(set(na) | set(nd)) if na.get(t) != nd.get(t)]
    if notas:
        linhas.append("notas: " + ", ".join(notas))
    outras = sorted(k for k in set(antes) | set(depois) if k not in ("acoes", "notas_auvp") and antes.get(k) != depois.get(k))
    if outras:
        linhas.append("outros campos mudam: " + ", ".join(outras))
    return linhas


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default=os.getenv("OPENCHRIS_URL"), help="endereço do painel")
    p.add_argument("--ambiente", help="arquivo .env com OPENCHRIS_APP_TOKEN")
    p.add_argument("--forcar", action="store_true", help="envia mesmo se o servidor tiver mudanças mais novas")
    p.add_argument("--baixar", action="store_true", help="traz a carteira do servidor para o arquivo local")
    args = p.parse_args()
    if not args.url:
        sys.exit("Informe --url (ou OPENCHRIS_URL).")
    base, tk = args.url.rstrip("/"), token(args.ambiente)
    servidor = chamar(f"{base}/api/carteira", tk)
    remota, origem = servidor["carteira"], servidor["origem"]

    if args.baixar:
        if LOCAL.exists():
            LOCAL.with_suffix(".json.bak").write_bytes(LOCAL.read_bytes())
        LOCAL.write_text(json.dumps(remota, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Carteira do servidor ({origem['fonte']}) gravada em {LOCAL.name}.")
        return

    local = json.loads(LOCAL.read_text(encoding="utf-8"))
    mudancas = resumo(remota, local)
    if not mudancas and origem["fonte"] == "servidor":
        print("O servidor já tem esta carteira.")
        return
    if not mudancas:
        mudancas = [f"mesma carteira; passa a ficar salva no servidor (hoje vem de: {origem['fonte']})"]
    salva = origem.get("salva_em")
    if salva and not args.forcar and remota != local:
        no_servidor = datetime.fromisoformat(salva).timestamp()
        if no_servidor > LOCAL.stat().st_mtime:
            sys.exit("A carteira do servidor foi salva depois da última mudança do arquivo local "
                     f"({salva[:16].replace('T', ' ')}). Rode com --baixar para trazê-la, ou --forcar para sobrescrever.")
    for linha in mudancas:
        print("-", linha)
    r = chamar(f"{base}/api/carteira", tk, local)
    print(f"Enviada. O servidor usa a carteira salva em {r['origem']['salva_em'][:16].replace('T', ' ')}.")


if __name__ == "__main__":
    main()
