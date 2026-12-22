"""Log in to Kite once a day:   python -m kite.login

1. It prints a login link. Open it, log in to Zerodha (user id, password, 2FA).
2. Zerodha sends your browser to your app's redirect URL (the page may not load - that is fine). Copy the whole address
   from the browser bar (it contains request_token=...) and paste it here.
3. The access token is saved in kite/kite_token.json (git-ignored) and is good until about 6 am the next day.
Your password / 2FA / TOTP are never stored."""
import sys

from kite import client


def main():
    kite = client.Kite(access_token=client.load_token())
    if kite.access_token:
        try:
            print(f"Already logged in today as {kite.profile().get('user_id')}. Nothing to do.")
            return
        except client.KiteError:
            kite.access_token = None
    print("Open this link and log in:\n\n  " + kite.login_url() + "\n")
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
