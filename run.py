import os

from mesa import create_app

app = create_app()


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "0.0.0.0").strip()
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = app.config["DEBUG"]

    # El debugger interactivo de Flask no debe exponerse a otros dispositivos.
    if host not in {"127.0.0.1", "localhost"} and debug:
        app.logger.warning("Desactivando debug al escuchar en la red local.")
        debug = False

    app.run(host=host, port=port, debug=debug)
