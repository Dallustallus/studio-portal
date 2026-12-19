import os

from app import create_app
from app.launcher import resolve_bind

app = create_app()

if __name__ == "__main__":
    # Default is this PC only. Settings → Network, or HOST=, can open the LAN.
    host, _src = resolve_bind()
    os.environ["STUDIO_BOUND"] = host
    app.config["BOUND_HOST"] = host
    app.run(
        host=host,
        port=int(os.environ.get("PORT", "5055")),
        debug=os.environ.get("FLASK_DEBUG", "1") == "1",
    )
