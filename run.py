import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    # Defaults suit this machine: 5000 is taken by webftp; 0.0.0.0 allows LAN access.
    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "5055")),
        debug=os.environ.get("FLASK_DEBUG", "1") == "1",
    )
