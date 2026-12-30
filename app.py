"""Run the ParkTime Flask app on localhost:5000."""
import os
import socket
import sys
import webbrowser
from pathlib import Path
from threading import Timer

# Keys can live in a private .env file next to this one, as NAME=value lines.
settings = Path(__file__).with_name(".env")
if settings.exists():
    for line in settings.read_text(encoding="utf-8-sig").splitlines():
        name, found, value = line.partition("=")
        if found and not name.lstrip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))

from server import app
from pages import pages

app.register_blueprint(pages)

if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # Greek text must not stop a console with another code page
    port = int(os.environ.get("PORT", "5000"))
    # Windows lets two servers share a port, so an old copy could answer instead of this one.
    if socket.socket().connect_ex(("127.0.0.1", port)) == 0:
        print(f"Το localhost:{port} χρησιμοποιείται ήδη, μάλλον από άλλο ανοιχτό ParkTime.")
        print("Πάτησε Ctrl+C στο τερματικό όπου τρέχει και ξαναδοκίμασε.")
        sys.exit(1)
    if sys.stdout.isatty():
        Timer(1, webbrowser.open, args=(f"http://localhost:{port}",)).start()
    print("Έλεγχος φωτογραφιών AI:", "ενεργός" if os.environ.get("GEMINI_API_KEY") else "ανενεργός (λείπει το GEMINI_API_KEY)")
    app.run(host="127.0.0.1", port=port)
