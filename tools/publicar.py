"""Publica no GitHub um snapshot dos arquivos atuais, sem o histórico local.

O repositório do GitHub é público e o histórico local antigo tem dados pessoais da carteira, então
nunca se faz push do branch de trabalho. Este script pega a árvore do último commit (HEAD), confere
que ela não leva dados pessoais e cria com ela um commit novo no branch `main` do GitHub, em cima
do que já está publicado lá. Só HEAD vai: o que não foi commitado fica de fora.

Uso: python tools/publicar.py "mensagem do commit"
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORIO = "https://github.com/XSirch/OpenChris.git"
BRANCH = "main"
# O EasyPanel guarda uma cópia do repositório que ainda acompanha o branch antigo `painel` e não
# sincroniza sem ele. Enquanto essa cópia não for apagada no servidor, `painel` segue igual a `main`.
ESPELHOS = ("painel",)
PROIBIDOS = re.compile(r"(^|/)(carteira\.local\.json|\.env(\..*)?|carteiras-auvp\.md)$|^dist/openchris/compose\.yaml$|^android/")
PERMITIDOS = {".env.example"}


def git(*args, entrada=None):
    r = subprocess.run(["git", *args], cwd=ROOT, input=entrada, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        sys.exit(f"git {' '.join(args)} falhou:\n{r.stderr.strip()}")
    return r.stdout.strip()


def conferir(arvore):
    """Recusa a publicação se a árvore levar arquivos ou dados pessoais."""
    arquivos = git("ls-tree", "-r", "--name-only", arvore).splitlines()
    ruins = [a for a in arquivos if PROIBIDOS.search(a) and Path(a).name not in PERMITIDOS]
    if ruins:
        sys.exit(f"Não publico: a árvore tem arquivos pessoais: {', '.join(ruins)}")
    exemplo = json.loads(git("show", f"{arvore}:openchris/carteira.json"))
    cheios = [k for k in ("precos_medios", "compras_pendentes", "posicoes_manuais", "notas_auvp") if exemplo.get(k)]
    if exemplo.get("ir", {}).get("vendas"):
        cheios.append("ir.vendas")
    if cheios:
        sys.exit(f"Não publico: openchris/carteira.json tem dados reais em {', '.join(cheios)}. Mova-os para carteira.local.json.")
    local = ROOT / "openchris" / "carteira.local.json"
    if local.exists():  # nomes de posições manuais (ex.: número da previdência) não podem aparecer em lugar nenhum
        dados = json.loads(local.read_text(encoding="utf-8"))
        for pos in dados.get("posicoes_manuais", []):
            for trecho in re.findall(r"\d{5,}", pos.get("nome", "")):
                achados = subprocess.run(["git", "grep", "-l", "-F", trecho, arvore], cwd=ROOT, capture_output=True, text=True)
                if achados.stdout.strip():
                    sys.exit(f"Não publico: um número de conta da carteira aparece em {achados.stdout.strip()}")


def main():
    mensagem = " ".join(sys.argv[1:]).strip() or git("log", "-1", "--format=%B")
    arvore = git("rev-parse", "HEAD^{tree}")
    conferir(arvore)
    remoto = git("ls-remote", REPOSITORIO, f"refs/heads/{BRANCH}")
    pai = []
    if remoto:
        git("fetch", "-q", REPOSITORIO, f"refs/heads/{BRANCH}")
        topo = remoto.split()[0]
        if git("rev-parse", f"{topo}^{{tree}}") == arvore:
            print("Nada a publicar: o GitHub já tem estes arquivos.")
            return
        pai = ["-p", topo]
    commit = git("commit-tree", arvore, *pai, entrada=mensagem + "\n")
    git("push", "-q", REPOSITORIO, f"{commit}:refs/heads/{BRANCH}", *(f"+{commit}:refs/heads/{b}" for b in ESPELHOS))
    print(f"Publicado {commit[:7]} em {REPOSITORIO} (branch {BRANCH}).")


if __name__ == "__main__":
    main()
