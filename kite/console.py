"""One way to print for every thread of a trader window, so two lines can never be glued together."""
import sys
import threading

_LOCK = threading.Lock()


def say(text=""):
    with _LOCK:
        sys.stdout.write(f"{text}\n")
        sys.stdout.flush()
