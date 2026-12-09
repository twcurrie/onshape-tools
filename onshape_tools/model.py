"""Feature building blocks: parameter helpers, constrained sketches, and a Builder that
adds features in order and can sync only what changed (see Builder)."""

import hashlib
import json
import math
import re

from . import api

MM = 0.001  # sketch geometry is in metres

# ------------------------------------------------------------------ parameters
def S(pid, v):
    return {"btType": "BTMParameterString-149", "parameterId": pid, "value": v}


def Q(pid, expr):
    return {"btType": "BTMParameterQuantity-147", "parameterId": pid, "expression": expr}


def E(pid, enum, v):
    return {"btType": "BTMParameterEnum-145", "parameterId": pid, "enumName": enum, "value": v}


def B(pid, v):
    return {"btType": "BTMParameterBoolean-144", "parameterId": pid, "value": v}


def QS(pid, *query_strings):
    return {"btType": "BTMParameterQueryList-148", "parameterId": pid,
            "queries": [{"btType": "BTMIndividualQuery-138", "queryString": q} for q in query_strings]}


ORIGIN = 'query=qCreatedBy(makeId("Origin"), EntityType.VERTEX);'


def plane_query(name):
    return f'query=qCreatedBy(makeId("{name}"), EntityType.FACE);'


VAR_RE = re.compile(r"#([A-Za-z_][A-Za-z0-9_]*)")


def check_variables(f, seen):
    """Fail, before any call, if an expression uses a #variable not assigned earlier."""
    defined = {n[1:] for n in seen if n.startswith("#")}
    for m in VAR_RE.finditer(json.dumps([p for p in f.get("parameters", []) if "expression" in p]
                                        + f.get("constraints", []))):
        if m.group(1) not in defined:
            raise SystemExit(f"'{f['name']}' uses #{m.group(1)}, which no earlier variable feature defines")


def feature_hash(f):
    return hashlib.sha1(json.dumps(f, sort_keys=True).encode()).hexdigest()[:16]


def feature(ftype, name, params):
    return {"btType": "BTMFeature-134", "featureType": ftype, "name": name, "parameters": params}


# --------------------------------------------------------------------- sketch
class Sketch:
    """Sketch entities with constraints. Positions are given as (number, expression) pairs:
    the number places the geometry, the expression (in Onshape variables) dimensions it."""

    def __init__(self, name, plane_qs):
        self.name, self.plane_qs = name, plane_qs
        self.entities, self.constraints = [], []
        self._n = 0

    def _id(self, prefix):
        self._n += 1
        return f"{prefix}{self._n}"

    def con(self, ctype, *params):
        self.constraints.append({"btType": "BTMSketchConstraint-2", "constraintType": ctype,
                                 "entityId": self._id("k"), "parameters": list(params)})

    def coincident(self, a, b):
        self.con("COINCIDENT", S("localFirst", a), S("localSecond", b))

    def dist_origin(self, point, direction, expr):
        """Dimension a point from the origin, HORIZONTAL (local x) or VERTICAL (local y)."""
        self.con("DISTANCE", S("localFirst", point), QS("externalSecond", ORIGIN),
                 E("direction", "DimensionDirection", direction), Q("length", expr))

    def dist(self, a, b, direction, expr):
        self.con("DISTANCE", S("localFirst", a), S("localSecond", b),
                 E("direction", "DimensionDirection", direction), Q("length", expr))

    def line(self, x0, y0, x1, y1):
        i = self._id("l")
        L = math.hypot(x1 - x0, y1 - y0) * MM
        self.entities.append({
            "btType": "BTMSketchCurveSegment-155", "entityId": i,
            "startPointId": f"{i}.start", "endPointId": f"{i}.end", "startParam": 0.0, "endParam": L,
            "geometry": {"btType": "BTCurveGeometryLine-117", "pntX": x0 * MM, "pntY": y0 * MM,
                         "dirX": (x1 - x0) * MM / L, "dirY": (y1 - y0) * MM / L}})
        return i

    def polygon(self, pts, hv=None):
        """Closed polygon through pts. hv[i] is 'H', 'V' or None for edge i (pts[i] -> pts[i+1])."""
        ids = [self.line(*pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts))]
        for i in range(len(ids)):
            self.coincident(f"{ids[i]}.end", f"{ids[(i + 1) % len(ids)]}.start")
            if hv and hv[i]:
                self.con("HORIZONTAL" if hv[i] == "H" else "VERTICAL", S("localFirst", ids[i]))
        return ids

    def rect(self, cx, cy, w, h, ex_cx, ex_cy, ex_w, ex_h):
        """Axis-aligned rectangle centred at (cx, cy), w x h; ex_* are the expressions."""
        ids = self.polygon([(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
                            (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)], hv="HVHV")
        self.dist(f"{ids[0]}.start", f"{ids[0]}.end", "HORIZONTAL", ex_w)
        self.dist(f"{ids[1]}.start", f"{ids[1]}.end", "VERTICAL", ex_h)
        self.dist_origin(f"{ids[0]}.start", "HORIZONTAL", f"({ex_cx}) - ({ex_w}) / 2")
        self.dist_origin(f"{ids[0]}.start", "VERTICAL", f"({ex_cy}) - ({ex_h}) / 2")
        return ids

    def circle(self, cx, cy, d, ex_cx, ex_cy, ex_d):
        i = self._id("c")
        self.entities.append({
            "btType": "BTMSketchCurve-4", "entityId": i, "centerId": f"{i}.center",
            "geometry": {"btType": "BTCurveGeometryCircle-115", "radius": d / 2 * MM,
                         "xCenter": cx * MM, "yCenter": cy * MM, "xDir": 1.0, "yDir": 0.0, "clockwise": False}})
        self.con("DIAMETER", S("localFirst", i), Q("length", ex_d))
        self.dist_origin(f"{i}.center", "HORIZONTAL", ex_cx)
        self.dist_origin(f"{i}.center", "VERTICAL", ex_cy)
        return i

    def arc(self, cx, cy, r, a0, a1):
        i = self._id("a")
        self.entities.append({
            "btType": "BTMSketchCurveSegment-155", "entityId": i, "centerId": f"{i}.center",
            "startPointId": f"{i}.start", "endPointId": f"{i}.end", "startParam": a0, "endParam": a1,
            "geometry": {"btType": "BTCurveGeometryCircle-115", "radius": r * MM, "xCenter": cx * MM,
                         "yCenter": cy * MM, "xDir": 1.0, "yDir": 0.0, "clockwise": False}})
        return i

    def slot(self, cx, cy, length, width, along, ex_cx, ex_cy, ex_len, ex_w):
        """A rounded slot centred at (cx, cy), `length` long along local "x" or "y", `width` across."""
        r, a = width / 2, (length - width) / 2
        pi = math.pi
        if along == "x":
            ends = [((cx + a, cy), -pi / 2, pi / 2), ((cx - a, cy), pi / 2, 3 * pi / 2)]
            sides = [(cx - a, cy - r, cx + a, cy - r), (cx + a, cy + r, cx - a, cy + r)]
        else:
            ends = [((cx, cy + a), 0.0, pi), ((cx, cy - a), pi, 2 * pi)]
            sides = [(cx + r, cy - a, cx + r, cy + a), (cx - r, cy + a, cx - r, cy - a)]
        l0, l1 = (self.line(*sd) for sd in sides)
        e0, e1 = (self.arc(*c, r, t0, t1) for c, t0, t1 in ends)
        for x, y in ((l0, e0), (e0, l1), (l1, e1), (e1, l0)):
            self.coincident(f"{x}.end", f"{y}.start")
            self.con("TANGENT", S("localFirst", x), S("localSecond", y))
        for ln in (l0, l1):
            self.con("HORIZONTAL" if along == "x" else "VERTICAL", S("localFirst", ln))
        self.con("RADIUS", S("localFirst", e0), Q("length", f"({ex_w}) / 2"))
        self.con("EQUAL", S("localFirst", e0), S("localSecond", e1))
        sign = {"x": ("HORIZONTAL", "VERTICAL"), "y": ("VERTICAL", "HORIZONTAL")}[along]
        half = f"(({ex_len}) - ({ex_w})) / 2"
        for e, sg in ((e0, "+"), (e1, "-")):
            along_c, across_c = (ex_cx, ex_cy) if along == "x" else (ex_cy, ex_cx)
            self.dist_origin(f"{e}.center", sign[0], f"{along_c} {sg} {half}")
        self.dist_origin(f"{e0}.center", sign[1], ex_cy if along == "x" else ex_cx)
        return [l0, e0, l1, e1]

    def feature(self):
        return {"btType": "BTMSketch-151", "featureType": "newSketch", "name": self.name,
                "parameters": [QS("sketchPlane", self.plane_qs)],
                "entities": self.entities, "constraints": self.constraints}


# ------------------------------------------------------------------ the build
class Builder:
    """Adds the features in order. Modes:
    rebuild  add every feature (the Part Studio must be empty);
    plan     compare with the saved state and record what sync would do, with no calls;
    sync     send only what changed: update edited features, add new ones at the end;
    adopt    record the state of a Part Studio that already matches, with no calls.
    """

    def __init__(self, ps, mode="rebuild", state=None):
        self.ps, self.mode = ps, mode
        self.state = state or {"features": {}}
        self.ids, self.seen, self.actions = {}, [], []
        self._new_seen = False
        self.check_vars = True

    def say(self, text):
        if self.mode == "rebuild":
            print(text)

    def _check(self, name, r):
        status = r.get("featureState", {}).get("featureStatus")
        if status not in ("OK", "INFO"):
            raise SystemExit(f"Feature '{name}' failed: {json.dumps(r.get('featureState'))[:800]}")
        return status

    def add(self, f):
        name, h = f["name"], feature_hash(f)
        if name in self.seen:
            raise SystemExit(f"Two features are called '{name}': names must be unique")
        self.seen.append(name)
        if self.check_vars:
            check_variables(f, self.seen)
        saved = self.state["features"].get(name)
        if self.mode == "adopt":
            if not saved:
                raise SystemExit(f"'{name}' has no saved feature id")
            saved["hash"] = h
            self.ids[name] = saved["id"]
            return saved["id"]
        if self.mode == "rebuild":
            fid, _, r = api.add_feature(self.ps, f)
            self.state.setdefault("serializationVersion", r.get("serializationVersion"))
            print(f"  {name:<34} {self._check(name, r)}")
        elif saved is None:
            self._new_seen = True
            self.actions.append(("add", name))
            if self.mode == "plan":
                fid = f"NEW_{len(self.seen)}"
            else:
                fid, _, r = api.add_feature(self.ps, f)
                print(f"  added   {name:<34} {self._check(name, r)}")
        else:
            fid = saved["id"]
            if self._new_seen:
                raise SystemExit(f"A new feature comes before '{name}'. Sync can only add at the end; "
                                 "add it in Onshape by hand, or rebuild with --rebuild.")
            if saved["hash"] != h:
                self.actions.append(("update", name))
                if self.mode == "sync":
                    r = api.update_feature(self.ps, fid, f, self.serialization_version())
                    print(f"  updated {name:<34} {self._check(name, r)}")
        self.ids[name] = fid
        if self.mode != "plan":
            self.state["features"][name] = {"id": fid, "hash": h}
        return fid

    def serialization_version(self):
        if not self.state.get("serializationVersion"):
            self.state["serializationVersion"] = api.features(self.ps)["serializationVersion"]
        return self.state["serializationVersion"]

    def removed(self):
        return [n for n in self.state["features"] if n not in self.seen]

    def variable(self, name, value_mm, description=""):
        p = [E("mode", "VariableMode", "ASSIGNED"), E("variableType", "VariableType", "LENGTH"),
             S("name", name), Q("lengthValue", f"{value_mm:g} mm")]
        if description:
            p.append(S("description", description))
        self.add(feature("assignVariable", f"#{name}", p))

    def created_by(self, name, etype="BODY"):
        return f'qCreatedBy(makeId("{self.ids[name]}"), EntityType.{etype})'

    def region(self, sketch_name):
        return f'query=qSketchRegion(makeId("{self.ids[sketch_name]}"));'

    def extrude(self, name, sketch, depth, op="NEW", opposite=False, start_offset=None, scope_all=True):
        p = [E("bodyType", "ExtendedToolBodyType", "SOLID"), E("operationType", "NewBodyOperationType", op),
             QS("entities", self.region(sketch)), E("endBound", "BoundingType", "BLIND"), Q("depth", depth),
             B("oppositeDirection", opposite)]
        if start_offset:
            p += [B("startOffset", True), E("startOffsetBound", "StartOffsetType", "BLIND"),
                  Q("startOffsetDistance", start_offset)]
        if op != "NEW":
            p.append(B("defaultScope", scope_all))
        return self.add(feature("extrude", name, p))

    def plane(self, name, base, offset, flip=False):
        return self.add(feature("cPlane", name, [
            QS("entities", plane_query(base)), E("cplaneType", "CPlaneType", "OFFSET"),
            Q("offset", offset), B("oppositeDirection", flip)]))


