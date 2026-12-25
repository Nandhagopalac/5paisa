"""Kite only accepts orders from the IP address registered for the app (SEBI static-IP rule). When your internet provider gives
you a new address, orders fail with "IP ... is not allowed to place orders for this app".

    python -m kite.authentication.update_ip            shows your current public IPv4, compares it with the one you registered
                                                       last time and, if different, copies the new one to the clipboard, opens the
                                                       Kite developer console and waits while you paste it there
    python -m kite.authentication.update_ip --set 1.2.3.4   only remember which IP is registered now

Kite offers no way to change the IP by program, so the last step (paste + save in the console) is yours. Zerodha limits how
often the IP can be changed (about once a week, check their static-IP page)."""
import argparse
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

import requests

CONSOLE = "https://developers.kite.trade/apps"
REGISTERED = Path(__file__).resolve().parents[1] / "registered_ip.txt"
IPV4 = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
SOURCES = ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://ipv4.seeip.org")   # all answer with an IPv4


def valid(text):
    return bool(IPV4.match(text or "")) and all(0 <= int(part) <= 255 for part in text.split("."))


def current_ip(get=requests.get):
    """Your public IPv4 as the internet sees it (the address Kite will see for your orders)."""
    errors = []
    for url in SOURCES:
        try:
            text = get(url, timeout=6).text.strip()
            if valid(text):
                return text
            errors.append(f"{url}: unexpected answer")
        except requests.RequestException as error:
            errors.append(f"{url}: {error.__class__.__name__}")
    raise RuntimeError("could not find your public IP (" + "; ".join(errors) + "). Are you online?")


def registered_ip(path=REGISTERED):
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if valid(text) else None


def remember(ip, path=REGISTERED):
    Path(path).write_text(ip + "\n", encoding="utf-8")


def to_clipboard(text):
    try:
        if sys.platform.startswith("win"):
            subprocess.run("clip", input=text.encode("utf-16"), check=True, shell=True)
        elif sys.platform == "darwin":
            subprocess.run("pbcopy", input=text.encode(), check=True)
        else:
            subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode(), check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def main(argv=None, get=requests.get, ask=input, say=print, open_page=webbrowser.open, clip=to_clipboard, path=REGISTERED):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--set", metavar="IP", help="only remember that this IP is registered in the Kite console now")
    args = parser.parse_args(argv)
    if args.set:
        if not valid(args.set):
            raise SystemExit(f"'{args.set}' is not an IPv4 address")
        remember(args.set, path)
        say(f"Remembered: {args.set} is the registered IP.")
        return 0
    try:
        now = current_ip(get)
    except RuntimeError as error:
        raise SystemExit(str(error))
    old = registered_ip(path)
    say(f"Your current public IP : {now}")
    say(f"Registered at Kite     : {old or 'unknown (first run)'}")
    if old == now:
        say("Same address: nothing to update.")
        return 0
    say(f"\nPropose: register {now} " + (f"(instead of {old})" if old else "") + " at Kite.")
    say("It is an IPv4 address. If an order is refused with a different address, your PC sends orders over IPv6: switch IPv6 off.")
    say("Zerodha limits how often it can be changed (about once a week): do it only when orders are refused.")
    say("Copied to the clipboard." if clip(now) else "(could not copy: select it above.)")
    if ask("Open the Kite developer console now? y/n [y]: ").strip().lower() in ("", "y", "yes"):
        open_page(CONSOLE)
        say(f"Opened {CONSOLE}: log in, open your app, paste {now} into the allowed IP box and save.")
    if ask(f"Press Enter AFTER you saved {now} in the console (type n to skip remembering): ").strip().lower() != "n":
        remember(now, path)
        say(f"Remembered {now} as the registered IP. Next run will compare against it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
