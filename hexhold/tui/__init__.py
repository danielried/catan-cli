"""The visual terminal interface (needs the ``textual`` package)."""


def run(**options):
    from .app import HexholdApp
    app = HexholdApp(**options)
    app.run()
    return app.return_code or 0
