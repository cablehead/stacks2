"""The panel's contract: each promise in contract.json, checked in WebKit.

panel.html is served from Sources/Stacks2 with a stand-in for the app's
store (window.webkit.messageHandlers.stacks), so no app, store or window is
needed and nothing shows on screen.

  ./contract                    every promise
  STACKS2_ONLY=menu.over ./contract
"""
import functools, http.server, json, os, socketserver, sys, threading
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "Sources", "Stacks2")

# The app's store, as the panel reaches it: append, log and cas, answered
# the way Xs.swift answers them.
STUB = """
(() => { let n = 0; const frames = [], cas = {};
  // a frame id as xs makes one, a SCRU128: the time in ms, a counter, random bits
  const scru = () => ((BigInt(Date.now()) << 80n) | (BigInt(++n) << 32n) | BigInt(Math.floor(Math.random() * 2 ** 32))).toString(36).padStart(25, '0');
  window.webkit = {messageHandlers: {stacks: {postMessage: (m) => {
    let out = null;
    if (m.cmd === 'append') { const id = scru(); const hash = m.body ? 'h' + id : null; if (hash) cas[hash] = m.body; const f = {id, topic: m.topic, meta: m.meta, hash}; frames.push(f); out = f; }
    else if (m.cmd === 'log') out = frames.slice();
    else if (m.cmd === 'cas') out = {text: cas[m.hash] || ''};
    if (m.id) setTimeout(() => window.__xsDone(m.id, out), 0);
  }}}};
})();"""


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=SRC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


def panel(b, port, width=1000, height=640):
    pg = b.new_page(viewport={"width": width, "height": height})
    pg.add_init_script(STUB)
    pg.goto(f"http://127.0.0.1:{port}/panel.html")
    pg.wait_for_function("window.__stacksReady === true", timeout=10000)
    return pg


def style(pg, sel, props):
    return pg.evaluate("([s, ps]) => { const c = getComputedStyle(document.querySelector(s)); return Object.fromEntries(ps.map(p => [p, c[p]])); }", [sel, props])


def menu_over(pg):
    pg.keyboard.press("Meta+k")
    pg.wait_for_selector(".menu-rows")
    # each row in view in the menu's scrolling box; rows scrolled out of it don't count
    covered = pg.evaluate("""() => { const box = document.querySelector('.menu-rows').getBoundingClientRect();
      return [...document.querySelectorAll('.menu-rows > *')].filter(r => {
      const b = r.getBoundingClientRect(); if (!b.height || b.top < box.top || b.bottom > box.bottom) return false;
      const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      return !(hit && r.contains(hit) || hit === r);
    }).map(r => r.textContent.trim().slice(0, 30)) }""")
    assert not covered, f"rows of the Actions menu are covered: {covered}"


def type_mono(pg):
    s = style(pg, "body", ["fontFamily", "fontSize", "letterSpacing"])
    assert s["fontFamily"].startswith("ui-monospace"), f"the body's font is {s['fontFamily']}"
    assert s["fontSize"] == "16px", f"the body's size is {s['fontSize']}"
    assert s["letterSpacing"] in ("normal", "0px"), f"the body's letter spacing is {s['letterSpacing']}"


def rows_tight(pg):
    s = style(pg, ".terserow", ["paddingTop", "paddingLeft", "columnGap"])
    assert (s["paddingTop"], s["paddingLeft"]) == ("4px", "8px"), f"a row's padding is {s['paddingTop']} by {s['paddingLeft']}"
    assert s["columnGap"] == "6px", f"a row's gap is {s['columnGap']}"


def picked_clip(pg):
    a = style(pg, ".preview.active", ["opacity", "backgroundColor", "boxShadow"])
    n = style(pg, ".preview.not-active", ["opacity", "filter"])
    assert n["opacity"] == "0.6", f"a clip not picked is at {n['opacity']}"
    assert n["filter"] == "none", f"a clip not picked is filtered: {n['filter']}"
    assert a["opacity"] == "1" and a["boxShadow"] != "none", f"the picked clip isn't lifted: {a}"
    bg = pg.evaluate("getComputedStyle(document.querySelector('.preview.active')).backgroundColor")
    assert bg not in ("rgba(0, 0, 0, 0)", "transparent"), "the picked clip has no background"
    alpha = pg.evaluate("(() => { const d = document.createElement('div'); d.style.background = 'var(--panel)'; document.body.append(d); const c = getComputedStyle(d).backgroundColor; d.remove(); return c; })()")
    a = float(alpha.rsplit("/", 1)[1].strip(" )")) if "/" in alpha else 1.0
    assert a >= 0.98, f"the panel is too see-through: {alpha}"


def settings_n3(pg):
    pg.evaluate("openMode('settings'); render()")
    pg.wait_for_selector(".settings > .card")
    names = pg.evaluate("[...document.querySelectorAll('.settings .card-head')].map(h => h.textContent.trim())")
    assert names == ["Panel", "Shortcut", "Password apps"], f"the settings cards are {names}"
    assert pg.locator(".top").count() == 0, "the filter bar shows while settings is open"
    beside = pg.evaluate("(() => { const t = document.querySelector('.settings dt').getBoundingClientRect(), d = document.querySelector('.settings dd').getBoundingClientRect(); return d.left > t.right && Math.abs(d.top - t.top) < 12; })()")
    assert beside, "a setting's control isn't beside its name"
    pg.fill("#opacity-input", "60")
    pg.dispatch_event("#opacity-input", "input")
    alpha = pg.evaluate("(() => { const d = document.createElement('div'); d.style.background = 'var(--panel)'; document.body.append(d); const c = getComputedStyle(d).backgroundColor; d.remove(); return c; })()")
    assert "/ 0.6" in alpha, f"the panel didn't follow the slider: {alpha}"
    pg.evaluate("window.__previousApp({id: 'com.example.vault', name: 'Vault'}); render()")
    pg.click("text=add Vault")
    assert pg.evaluate("state.passwordApps.some(a => a.id === 'com.example.vault')"), "the app you were in wasn't added"


def n3_parts(pg):
    grey = lambda v: pg.evaluate(f"(() => {{ const d = document.createElement('div'); d.style.background = 'var({v})'; document.body.append(d); const c = getComputedStyle(d).backgroundColor; d.remove(); return c; }})()")
    bg = lambda sel: pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).backgroundColor")
    assert bg(".footer") == grey("--neutral-3"), "the footer isn't n3's bar grey"
    assert bg(".top") == grey("--neutral-3"), "the top bar isn't n3's bar grey"
    assert bg(".terserow.highlight") == grey("--neutral-3"), "a picked row isn't n3's picked grey"
    assert pg.locator(".meta.card").count() == 1, "the details box isn't an n3 card"
    pg.keyboard.press("Meta+k"); pg.wait_for_selector(".menu-rows")
    m = pg.evaluate("""(() => { const m = document.querySelector('.menu-bottom').getBoundingClientRect(), s = document.querySelector('.stage').getBoundingClientRect(), b = document.querySelector('.footer [data-act="back"]').getBoundingClientRect(), c = getComputedStyle(document.querySelector('.menu-bottom'));
      return {right: Math.abs(m.right - b.right), bottom: Math.abs(m.bottom - s.bottom), bg: c.backgroundColor}; })()""")
    assert m["right"] < 2 and m["bottom"] < 2, f"the Actions menu doesn't rise from the footer with its right edge on its button: {m}"
    assert m["bg"] == grey("--neutral-3"), f"the Actions menu isn't solid: {m['bg']}"
    sizes = pg.evaluate("[getComputedStyle(document.querySelector('.menu-rows .terserow')).fontSize, getComputedStyle(document.querySelector('.footer')).fontSize]")
    assert sizes[0] == sizes[1], f"a menu row is {sizes[0]}, the footer {sizes[1]}"


def seed(pg):
    names = pg.evaluate("state.stacks.map(s => s.name)")
    for n in ["Yak", "Research", "Notes"]:
        assert n in names, f"no sample stack {n}: {names}"
    picked = pg.evaluate("document.querySelector('.terserow.selected, .terserow[aria-selected=true], .terserow.hover')?.textContent || ''")
    assert "Ship the panel" in picked or pg.locator("text=Ship the panel").count() > 0, "the newest clip isn't shown"


CHECKS = {"menu.over": menu_over, "type.mono": type_mono, "rows.tight": rows_tight, "picked.clip": picked_clip, "settings.n3": settings_n3, "n3.parts": n3_parts, "seed": seed}


def main():
    promises = json.load(open(os.path.join(ROOT, "contract.json")))["promises"]
    missing = [p["id"] for p in promises if p["id"] not in CHECKS]
    if missing: raise SystemExit(f"no check for: {', '.join(missing)}")
    if os.environ.get("STACKS2_ONLY"): promises = [p for p in promises if p["id"] in os.environ["STACKS2_ONLY"].split(",")]
    port = serve()
    failed = 0
    with sync_playwright() as p:
        b = p.webkit.launch()
        for pr in promises:
            pg = panel(b, port)
            try:
                CHECKS[pr["id"]](pg)
                print(f"ok      {pr['id']}: {pr['says']}")
            except Exception as e:
                failed += 1
                print(f"BROKEN  {pr['id']}: {pr['says']}\n        {str(e).splitlines()[0]}")
            finally:
                pg.close()
        b.close()
    print(f"{len(promises) - failed} of {len(promises)} promises kept")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
