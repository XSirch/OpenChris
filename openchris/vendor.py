"""Baixa a biblioteca de gráficos (ECharts) e a fonte Sora para static/vendor, conferindo o checksum.

Roda na construção da imagem (Dockerfile) e, localmente, com `python -m openchris.vendor`.
"""
import hashlib
import urllib.request
from pathlib import Path

DESTINO = Path(__file__).with_name("static") / "vendor"
ARQUIVOS = {
    "echarts.min.js": ("https://cdn.jsdelivr.net/npm/echarts@5.6.0/dist/echarts.min.js",
                       "bf4a223524e40b77c304bec67e1222cf551f14880cf42c69dc046558e11c07b1"),
    "sora.woff2": ("https://cdn.jsdelivr.net/npm/@fontsource-variable/sora@5.3.0/files/sora-latin-wght-normal.woff2",
                   "fa26406eeda9a3c6ec3d9ea8813c3045d6dc755e30c716d5c094e8ef43be5a7f"),
}


def baixar():
    DESTINO.mkdir(parents=True, exist_ok=True)
    for nome, (url, sha) in ARQUIVOS.items():
        with urllib.request.urlopen(url, timeout=60) as resposta:
            dados = resposta.read()
        if hashlib.sha256(dados).hexdigest() != sha:
            raise SystemExit(f"{nome}: o arquivo baixado não confere com o checksum esperado.")
        (DESTINO / nome).write_bytes(dados)
        print(f"{nome}: {len(dados)} bytes")


if __name__ == "__main__":
    baixar()
