"""A command line for a project's build script:

    python build.py --plan            show what changed since the last sync (no calls)
    python build.py                   send only those changes (about 1 call each)
    python build.py --finish          ... then run the project's finish step (names, assembly)
    python build.py --adopt           record the state of a Part Studio that already matches
    python build.py --rebuild --yes   delete every feature and add them all again
    python build.py --new             make a new document and build it

Set ONSHAPE_DRY_RUN=1 to make any API call an error, ONSHAPE_MAX_CALLS to change the budget.
"""

import json
import sys
from pathlib import Path

from . import api
from .model import Builder


def run(build, folder, doc_name, finish=None, argv=None):
    """build(b) adds the features through Builder b. finish(doc) runs after a rebuild or with --finish.
    The document ids and the sync state are kept in folder/onshape_doc.json and onshape_state.json."""
    args = set(sys.argv[1:] if argv is None else argv)
    folder = Path(folder)
    doc_file, state_file = folder / "onshape_doc.json", folder / "onshape_state.json"
    if "--new" in args or not doc_file.exists():
        did, wid, eid = api.create_document(doc_name)
        doc_file.write_text(json.dumps({"did": did, "wid": wid, "eid": eid}, indent=2) + "\n")
        args |= {"--rebuild", "--yes"}
    doc = json.loads(doc_file.read_text())
    ps = api.studio_path(doc["did"], doc["wid"], doc["eid"])
    state = json.loads(state_file.read_text()) if state_file.exists() else {"features": {}}

    def save():
        state_file.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")

    def go(mode):
        b = Builder(ps, mode, state)
        build(b)
        return b

    if "--adopt" in args:
        go("adopt")
        save()
        print(f"Recorded {len(state['features'])} features; no calls made")
        return

    if "--rebuild" in args:
        if "--yes" not in args:
            raise SystemExit("--rebuild deletes every feature and adds them again, one call each. "
                             "Add --yes (and raise ONSHAPE_MAX_CALLS) if you mean it.")
        for f in reversed(api.features(ps)["features"]):
            api.delete_feature(ps, f["featureId"])
        state.clear()
        state["features"] = {}
        try:
            go("rebuild")
        finally:
            save()
        if finish:
            finish(doc)
    else:
        plan = go("plan")
        removed = plan.removed()
        for action, name in plan.actions:
            print(f"  {action:<7} {name}")
        for name in removed:
            print(f"  delete  {name}")
        n = len(plan.actions) + len(removed)
        updates = any(a == "update" for a, _ in plan.actions)
        cost = n + (1 if updates and not state.get("serializationVersion") else 0)
        print(f"{n} change(s), about {cost} call(s)" if n else "Onshape is up to date")
        if "--plan" in args:
            return
        if n:
            try:
                go("sync")
                for name in removed:
                    api.delete_feature(ps, state["features"].pop(name)["id"])
                    print(f"  deleted {name}")
            finally:
                save()
        if finish and "--finish" in args:
            finish(doc)
    print(f"{api.calls} call(s) made. Part Studio: {api.url_of(doc['did'], doc['wid'], doc['eid'])}")
