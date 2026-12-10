import logging

from waitress import serve

from . import cotacoes, pluggy
from .web import create_app

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = create_app()
    pluggy.iniciar_agenda()
    cotacoes.iniciar_agenda()
    serve(app, host="0.0.0.0", port=8000, threads=4)
