"""Log in to Kite once a day:   python -m kite.authentication.login

1. It prints a login link. Open it, log in to Zerodha (user id, password, 2FA).
2. Zerodha sends your browser to your app's redirect URL (the page may not load - that is fine). Copy the whole address
   from the browser bar (it contains request_token=...) and paste it here.
3. The access token is saved in kite/kite_token.json (git-ignored) and is good until about 6 am the next day.
Your password / 2FA / TOTP are never stored."""
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from kite import client

PORT = 3003   # the redirect URL of the Kite app: http://localhost:3003


def wait_for_token(port=PORT, timeout=300):
    """Listen on localhost for the redirect after the Zerodha login and return its request_token (None on timeout / port busy)."""
    found = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            token = (parse_qs(urlparse(self.path).query).get("request_token") or [""])[0]
            if token:
                found["token"] = token
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h3>Kite login received - you can close this tab and go back to the terminal.</h3>"
                             if token else b"<h3>No request_token in this address.</h3>")

        def log_message(self, *args):
            pass

    try:
        server = HTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        return None
    server.timeout = 1
    waited = 0
    while "token" not in found and waited < timeout:
        server.handle_request()
        waited += 1
    server.server_close()
    return found.get("token")


def main():
    kite = client.Kite(access_token=client.load_token())
    if kite.access_token:
        try:
            print(f"Already logged in today as {kite.profile().get('user_id')}. Nothing to do.")
            return
        except client.KiteError:
            kite.access_token = None
    print("Opening the Zerodha login in your browser. Log in there; this window then continues by itself.\n"
          "(If it does not open, use this link:  " + kite.authentication.login_url() + ")\n")
    webbrowser.open(kite.authentication.login_url())
    token = wait_for_token()
    if not token:   # port busy or nothing came back: the old way
        pasted = input("Paste the address you were sent to (or just the request_token): ")
        token = client.token_from_text(pasted)
    if not token:
        sys.exit("Nothing pasted.")
    data = kite.generate_session(token)
    client.save_token(data["access_token"])
    print(f"Logged in as {data.get('user_id')}. Token saved for today.")


if __name__ == "__main__":
    try:
        main()
    except client.KiteError as error:
        raise SystemExit(f"Kite: {error}")
