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


STREAMLIT_LOGGERS = ("streamlit.runtime.caching.cache_data_api", "streamlit.runtime.caching.cache_resource_api",
                     "streamlit.runtime.scriptrunner_utils.script_run_context",
                     "streamlit.runtime.state.session_state_proxy")
STREAMLIT_NOISE = ("No runtime found", "missing ScriptRunContext", "to view a Streamlit app on a browser")


class _DropStreamlitNoise:
    """A log filter: drops the notices Streamlit prints when its helper code is imported outside a Streamlit page."""

    def filter(self, record):
        return not any(text in record.getMessage() for text in STREAMLIT_NOISE)


def quiet_streamlit():
    """The NiceGUI app reuses code that was written for the Streamlit dashboard and imports streamlit for its cache.
    Streamlit then prints 'No runtime found, using MemoryCacheStorageManager' although no Streamlit page is running.
    This hides only those notices (a filter, because Streamlit resets the level of its own loggers when they are made)."""
    import logging
    for name in STREAMLIT_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, _DropStreamlitNoise) for f in logger.filters):
            logger.addFilter(_DropStreamlitNoise())


def ignore_connection_reset(loop, context):
    """asyncio exception handler: a browser tab or feed that closes abruptly makes Windows raise 'WinError 10054 An
    existing connection was forcibly closed' inside asyncio, which prints a long traceback that means nothing here.
    Everything else goes to asyncio's normal handler."""
    if isinstance(context.get("exception"), ConnectionResetError):
        return
    loop.default_exception_handler(context)
