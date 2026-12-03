"""Reload the dashboard page by itself when Streamlit shows its 'Connection error' box.

The box (for example "Cached ForwardMsg MISS") appears in the browser after a sleep, a network blink or a
server restart; the page stays frozen until it is refreshed by hand. install() adds a tiny script that
looks for that box every 2 seconds and reloads the page, at most once every 15 seconds (so a server that is
really stopped cannot cause a reload storm)."""
import streamlit.components.v1 as components

SCRIPT = """
<script>
(function () {
  var page;
  try { page = window.parent; page.document.body; } catch (e) { return; }
  if (page.__niftyAutoReload) { return; }
  page.__niftyAutoReload = true;
  var WORDS = ["Cached ForwardMsg MISS", "Connection error", "Failed to process a Websocket message"];
  var KEY = "nifty_auto_reload_at", GAP_MS = 15000;
  function broken() {
    var boxes = page.document.querySelectorAll('[role="dialog"], [data-testid="stDialog"]');
    for (var i = 0; i < boxes.length; i++) {
      var text = boxes[i].innerText || "";
      for (var j = 0; j < WORDS.length; j++) { if (text.indexOf(WORDS[j]) !== -1) { return true; } }
    }
    return false;
  }
  setInterval(function () {
    if (!broken()) { return; }
    var last = 0, now = Date.now();
    try { last = Number(page.sessionStorage.getItem(KEY)) || 0; } catch (e) {}
    if (now - last < GAP_MS) { return; }
    try { page.sessionStorage.setItem(KEY, String(now)); } catch (e) {}
    page.location.reload();
  }, 2000);
})();
</script>
"""


def install():
    """Call once near the top of the app. Does nothing if the script cannot be added."""
    try:
        components.html(SCRIPT, height=0)
    except Exception:  # noqa: BLE001 - the dashboard must keep working without it
        pass
