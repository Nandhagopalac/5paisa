"""Stop py5paisa from filling the console with one line per REST call.

The library prints "HH:MM:SS | Success" after every request, and "Expecting value: line 1 column 1 (char 0)" when 5paisa
answers with an empty reply (normal when the market is closed or the server is busy; the dashboard already treats
that as "no data" and retries). Everything else the library reports is still printed."""
import sys

HIDDEN_PREFIXES = ("Success", "Expecting value: line 1 column 1")


def _show(record):
    return not str(record["message"]).startswith(HIDDEN_PREFIXES)


def quiet():
    """Call after py5paisa has been imported (the library sets up its own console output when it loads)."""
    try:
        from loguru import logger
        logger.remove()
        logger.add(sys.stdout, level="INFO", filter=_show,
                   format="<green>{time:HH:mm:ss}</green> | <bold>{message}</bold>")
        return True
    except Exception:  # noqa: BLE001 - noisy console is better than a dashboard that will not start
        return False
