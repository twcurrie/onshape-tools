# onshape-tools

Build native, editable Onshape Part Studios from Python: variables, constrained
sketches and features, not imported meshes. No dependencies beyond the standard library.

Free Onshape accounts have a limited API call allowance, so these tools aim to
spend as few as possible.

- **Sync, don't rebuild.** `onshape_state.json` keeps each feature's Onshape id and a hash
  of its definition. A sync updates only the features whose definition changed and adds
  new ones at the end. Changing one dimension costs 1 to 3 calls, not one per feature.
- **Plan first, for free.** `--plan` prints what a sync would send and its cost, with no calls.
- **Catch mistakes offline.** Before any call, every `#variable` an expression uses must be
  assigned by an earlier variable feature, and feature names must be unique.
- **A call budget.** Every call is counted and logged to `.onshape_calls.log`. A run stops at
  `ONSHAPE_MAX_CALLS` (default 40). `ONSHAPE_DRY_RUN=1` makes any call an error.
- **No full rebuild by accident.** `--rebuild` needs `--yes`.

## Use

Put `ONSHAPE_ACCESS_KEY` and `ONSHAPE_SECRET_KEY` in a git-ignored `.env`, or in the
environment. Point `ONSHAPE_ENV_FILE` at the file if it isn't in the working folder.

```python
from onshape_tools import Sketch, plane_query, run

def build(b):
    b.variable("W", 40)
    sk = Sketch("Plate sketch", plane_query("Top"))
    sk.rect(0, 0, 40, 30, "0 mm", "0 mm", "#W", "30 mm")
    b.add(sk.feature())
    b.extrude("Plate", "Plate sketch", "4 mm")

run(build, folder=".", doc_name="Plate")
```

```
python build.py --plan            # what changed, and the cost; no calls
python build.py                   # send only the changes
python build.py --finish          # then run your finish(doc) step (part names, assembly)
python build.py --adopt           # record the state of a Part Studio that already matches
python build.py --rebuild --yes   # delete and re-add everything
python build.py --new             # new document
```

See `examples/plate.py`.

## Onshape gotchas learnt the hard way

- Sketch geometry is in metres (`MM = 0.001`); expressions carry their own units.
- Plane normals: Front is −y, Top is +z, Right is +x. Sketch local (x, y) is world (x, z)
  on Front, (x, y) on Top, (y, z) on Right.
- An extrude toward +y from the Front plane needs `oppositeDirection` true, and a start
  offset needs `startOffsetOppositeDirection` set the same way.
- Extrudes with a start offset sometimes fail (new bodies, some cuts). Sketching on an
  offset construction plane (`b.plane(...)`) works every time.
- Picking a sketch region by `qContainsPoint` needs a point on the sketch plane, and goes
  stale when dimensions change. `qLargest` / `qSmallest` on `qSketchRegion` survive edits.
- Update a feature with POST `.../features/featureid/{id}` and `{feature, serializationVersion}`;
  no microversion is needed. A failing feature's status says `REGEN_ERROR` and little more,
  so check inputs offline first.
- Part metadata property ids: Name `57f3fb8efa3416c06701d60d`, Appearance
  `57f3fb8efa3416c06701d60c`. No need to GET them first.
- A sync can only append. To insert a feature mid-history, add it in Onshape by hand and
  run `--adopt`, or rebuild.
- Edits made in the Onshape UI are overwritten only for the features a sync updates.
