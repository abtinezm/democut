"""Exercise every look through the real Studio gallery; retain local evidence.

Run explicitly with ``python tests/studio_looks_review.py`` after the motion
engine has been installed locally. Not part of stdlib unittest discovery:
this visual review requires a real bundled Chrome and may be sandbox-blocked.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.chrome import Chrome
from democut import looks, server
from democut.operations import App

OUT = ROOT / "exports" / "phase24" / "studio"
OUT.mkdir(parents=True, exist_ok=True)
AUDIT = (ROOT / "tools" / "studio_audit.js").read_text(encoding="utf-8")
QUIET = ("import('/app.js').then(({app}) => !app.boardBusy && !app.busy && "
         "Boolean(app.board) && !app.boardError && "
         "[...document.images].every(i => i.complete && i.naturalWidth))")
app = App(ROOT / "out" / "phase24-studio-projects")
service = server.Server(app, 0).start()
results = []
try:
    with Chrome(1440, 900) as page:
        page.go(service.url + "#token=" + service.token)
        page.wait("document.querySelector('[data-key=try]')")
        page.click("[data-key=try]")
        page.wait("document.querySelectorAll('.track').length > 0", 90)
        page.run("location.hash = location.hash.replace(/[^/]*$/, 'style')")
        page.wait("document.querySelector('main.s-style')", 30)
        page.wait(QUIET, 120)
        for slug in looks.available():
            page.click('input[name=look][value="' + slug + '"]')
            page.wait("import('/app.js').then(({app}) => app.project.style.look === "
                      + json.dumps(slug) + ")", 30)
            page.wait(QUIET, 120)
            # Wait for the debounced change and its saved server response.
            page.wait("Promise.all([import('/app.js'),import('/api.js')]).then(async ([a,b]) => "
                      "(await b.call('get_project', {project:a.app.project.id})).style.look === "
                      + json.dumps(slug) + ")", 30)
            page.wait(QUIET, 120)
            state = page.run("import('/app.js').then(({app}) => ({style:app.project.style,"
                             "error:app.boardError, gallery:document.querySelectorAll('.gallery-row input').length,"
                             "ranges:[...document.querySelectorAll('.knobs input[type=range]')].map(i=>"
                             "({name:i.dataset.key,min:Number(i.min),max:Number(i.max),value:Number(i.value)}))}))")
            assert state["gallery"] == 11, state
            assert state["style"]["look"] == slug and not state["error"], state
            for knob in state["ranges"]:
                assert knob["min"] <= knob["value"] <= knob["max"], knob
            for language in ("en", "fr"):
                page.run("Promise.all([import('/i18n.js'),import('/app.js')]).then(([i,a]) => "
                         "{i.setLanguage(" + json.dumps(language) + ");a.draw()})")
                page.wait(QUIET, 60)
                for width, height in ((1440, 900), (1024, 768)):
                    page.resize(width, height)
                    page.rest()
                    remarks = page.run(AUDIT)
                    page.shot(OUT / (slug + "-" + language + "-" + str(width) + ".png"))
                    results.append(dict(look=slug, language=language, width=width,
                                        remarks=remarks, state=state))
            print(slug + ": gallery, saved selection, rendered preview, bounds checked", flush=True)
        errors = page.said
        assert not errors, errors
    (OUT / "review.json").write_text(json.dumps({"results": results, "browser_errors": errors},
                                               indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Studio review complete: " + str(len(results)) + " states", flush=True)
finally:
    service.close()
    app.close()
