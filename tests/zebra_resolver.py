#!/usr/bin/env python3
"""Port of Zebra 1.1.36's dependency resolver (ZBDependencyResolver/ZBQueue).

usage: zebra_resolver.py DPKG_STATUS [--fresh] [EXTRA_PACKAGES_FILE...]
Prints the queue order and fails on anything Zebra would report as an issue.
EXTRA_PACKAGES_FILE are indexes of other sources added in Zebra.
"""
import functools, json, re, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from build import parse, newer, ARCH
cfg = json.loads((root / "packages.json").read_text())
args = [a for a in sys.argv[1:] if a != "--fresh"]
inst = [p for p in parse(Path(args[0]).read_text(errors="replace")) if "ok installed" in p.get("Status", "")]
if "--fresh" in sys.argv:
    keep = set(cfg["bootstrap"])
    ours = {p["Package"] for p in parse((root / "docs/Packages").read_text())} - keep
    inst = [p for p in inst if p["Package"] not in ours | {"curl", "libcurl4"}
            and not p["Package"].startswith(cfg["prefix"])]
remote = [p for f in [root / "docs/Packages", *map(Path, args[1:])]
          for p in parse(f.read_text(errors="replace")) if p.get("Architecture") in (ARCH, "all")]

def split(dep):
    m = re.fullmatch(r"([^(]+)\(([<>=]+)(.*)\)", dep)
    return m.groups() if m else (dep, None, None)
def sat(v, op, want):
    if op is None:
        return True
    gt, lt = newer(v, want), newer(want, v)
    return {"<<": lt, "<=": not gt, "=": not gt and not lt, ">=": not lt, ">>": gt}[op]
def provides(p):
    return [split(x.replace(" ", "")) for x in p.get("Provides", "").split(",") if x.strip()]
def deps(p):
    return [d.replace(" ", "").replace("\n", "") for f in ("Depends", "Pre-Depends")
            for d in p.get(f, "").split(",") if d.strip()]
queued, order = set(), []
def resolved(dep):
    if "|" in dep:
        return any(resolved(d) for d in dep.split("|"))
    n, op, v = split(dep)
    if n in queued:
        return True
    for p in inst:
        if p["Package"] == n:
            return sat(p["Version"], op, v)
    return any(n == pn and (op is None or (pv and sat(pv, op, v))) for p in inst for pn, _, pv in provides(p))
def find(dep):
    n, op, v = split(dep)
    best = lambda c: functools.reduce(lambda a, b: b if newer(b["Version"], a["Version"]) else a, c) if c else None
    return (best([p for p in remote if p["Package"] == n and sat(p["Version"], op, v)])
            or best([p for p in remote if any(pn == n and (op is None or (pv and sat(pv, op, v)))
                                              for pn, _, pv in provides(p))]))
def calc(p):
    for dep in [d for d in deps(p) if not resolved(d)]:
        for d in dep.split("|"):
            q = find(d)
            if q:
                if q["Package"] not in order:
                    order.append(q["Package"])
                    queued.update({q["Package"], *(x[0] for x in provides(q))})
                calc(q)
                break
        else:
            sys.exit(f"ZEBRA ISSUE: {p['Package']} cannot resolve {dep}")
top = next(p for p in remote if p["Package"] == cfg["prefix"] + ".all")
queued.add(top["Package"])
calc(top)
print(" ".join(order))
bad = {"mobilesubstrate", "com.ex.substitute", "org.coolstar.libhooker", "com.saurik.substrate.safemode"} & set(order)
if bad:
    sys.exit(f"ZEBRA picks packages that conflict with ElleKit: {bad}")
print(f"ZEBRA OK ({len(order) + 1} packages)")
