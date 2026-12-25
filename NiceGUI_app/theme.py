"""Fonts and extra style rules of the NiceGUI page (on top of the Streamlit dashboard's own style sheet)."""

# The font loads in the background (media="print" until it has arrived): a slow or blocked internet connection can no longer keep
# the page blank. Until then the page shows in Segoe UI / Arial and switches to Source Sans by itself.
FONT_LINK = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
             '<link rel="stylesheet" media="print" onload="this.media=\'all\'" '
             'href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700;800&display=swap">')
EXTRA_CSS = """
.m-scroll tr:first-child th{position:sticky;top:0;z-index:2}
/* the font of the Streamlit dashboard (Source Sans), so letters look the same */
body,.q-field,.q-menu,.q-item,.q-table,.q-btn{font-family:"Source Sans 3","Source Sans Pro",-apple-system,"Segoe UI",Arial,sans-serif !important}
body{background:#eef2f8;margin:0;font-size:14px}
.q-tabs{background:#dfe6f3;border-radius:12px;padding:4px 6px}
.q-tab{border-radius:9px;min-height:36px;padding:0 16px}
.q-tab__label{font-weight:700;font-size:15px;color:#475569}
.q-tab--active{background:#14213d}.q-tab--active .q-tab__label{color:#fff}
.q-tab__indicator{display:none}
.q-tab-panels,.q-tab-panel{background:transparent !important;padding:6px 0 !important}
.nicegui-content{padding:6px 10px !important;gap:6px !important;align-items:stretch !important;max-width:100% !important}
.q-field__control{min-height:28px !important;height:28px !important}
.decide .verdict{font-weight:800;font-size:13px;padding:1px 8px;border-radius:5px;display:inline-block}
.v-go{background:#16a36a;color:#fff}.v-put{background:#dc2626;color:#fff}.v-call{background:#16a36a;color:#fff}@keyframes sigblink{0%,100%{opacity:1}50%{opacity:.25}}.blink{animation:sigblink 1s ease-in-out infinite}.v-wait{background:#e2e8f0;color:#475569}.v-no{background:#fee2e2;color:#b91c1c}
.up{color:#059669}.dn{color:#dc2626}.flat{color:#64748b}
.rcs{display:flex;flex-wrap:wrap;gap:3px;margin-top:3px}.rc{font-size:11px;border-radius:4px;padding:0 6px}
.rok{background:#ecfdf5;color:#047857}.rno{background:#fee2e2;color:#b91c1c;font-weight:600}
.stack{display:flex;flex-direction:column;gap:6px;width:100%}
.b-panel{order:7}.panel-row{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}
.panel-left{flex:1 1 480px;min-width:0}.panel-right{flex:1 1 320px;min-width:0}
.b-status{order:0}.b-decide{order:1}.b-glance{display:none}.b-nifty{order:2}.b-nse{order:3}.b-card{order:4}.b-pair{order:4}.b-more{order:5}.b-sig{order:6}
.h-glance{display:none}
/* half-width window (split screen): the trading numbers first, the 50 stocks last, bigger text */
@media (max-width:1000px){
  .h-card{display:none}.h-glance{display:block}
  .b-card{display:none}.b-glance{display:block;order:2}.b-pair{order:3}.b-more{order:3}.b-sig{order:4}.b-nifty{order:5}.b-nse{order:6}
  .wrap{grid-template-columns:1fr !important}.side{order:-1;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
  .tables{grid-template-columns:repeat(2,1fr) !important}
  .topbar .chip{font-size:.8rem}
  table.tbl{font-size:12px !important}
}
@media (max-width:560px){.tables{grid-template-columns:1fr !important}}
"""


# The Live cards are rebuilt several times a second, which would shut a <details> the moment it is opened.
# This remembers what the viewer chose (per data-keep name) and puts it back after every rebuild.
KEEP_OPEN_SCRIPT = """<script>
(function(){var keep={};
document.addEventListener('toggle',function(e){var d=e.target;if(d&&d.dataset&&d.dataset.keep){keep[d.dataset.keep]=d.open;}},true);
function restore(){document.querySelectorAll('details[data-keep]').forEach(function(d){var v=keep[d.dataset.keep];if(v!==undefined&&d.open!==v){d.open=v;}});}
new MutationObserver(restore).observe(document.documentElement,{childList:true,subtree:true});})();
</script>"""
