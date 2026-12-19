#!/usr/bin/env python3
"""Dry-run apt against the built repo and check the install order.

usage: simulate.py DATA_DIR [--fresh]
DATA_DIR holds a copy of the phone's var/lib/apt/lists and Library/dpkg/status.
--fresh removes everything the bundle installs from the status first.
"""
import json, re, shutil, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parent.parent
data = Path(sys.argv[1]).resolve()
cfg = json.loads((root / "packages.json").read_text())
t = Path(tempfile.mkdtemp())
for d in ("lists/partial", "cache/archives/partial", "etc/preferences.d", "src"):
    (t / d).mkdir(parents=True)
status = (data / "Library/dpkg/status").read_text(errors="replace")
if "--fresh" in sys.argv:
    drop = {p for s in cfg["stages"] for p in s["system"] + s["mirror"]} - {"gzip", "sudo"}
    drop |= {"openssh-server", "openssh-client", "openssh-sftp-server"}
    status = "\n\n".join(b for b in status.split("\n\n")
                         if not (m := re.search(r"^Package: (\S+)", b, re.M)) or m[1] not in drop)
(t / "status").write_text(status)
src = [f"deb [trusted=yes] file:{root}/docs ./"]
for p in (data / "var/lib/apt/lists").glob("*_Packages"):
    if "cocobai" in p.name:
        continue  # a fresh phone does not have the original sources
    d = t / "src" / p.name
    d.mkdir()
    shutil.copy(p, d / "Packages")
    src.append(f"deb [trusted=yes] file:{d} ./")
(t / "sources.list").write_text("\n".join(src) + "\n")
o = {"Dir::State::lists": t / "lists", "Dir::State::status": t / "status", "Dir::Cache": t / "cache",
     "Dir::Etc": t / "etc", "Dir::Etc::sourcelist": t / "sources.list", "Dir::State::extended_states": t / "ext",
     "APT::Architecture": "iphoneos-arm", "APT::Architectures::": "iphoneos-arm", "APT::Install-Recommends": "0"}
opts = [x for k, v in o.items() for x in ("-o", f"{k}={v}")]
def apt(*a):
    r = subprocess.run(["apt-get", *opts, *a], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-4000:] + r.stderr[-4000:])
    return r.stdout
apt("update")
out = apt("-s", *(["dist-upgrade"] if "--upgrade" in sys.argv else ["install", cfg["prefix"] + ".all"]))
print(out)
ev = [(m[1], m[2]) for m in re.finditer(r"^(Inst|Conf|Remv) (\S+)", out, re.M)]
assert not [p for a, p in ev if a == "Remv"], "something would be removed"
pos = {e: i for i, e in enumerate(ev)}
for i, st in enumerate(cfg["stages"][1:], 1):
    prev = pos.get(("Conf", f"{cfg['prefix']}.{cfg['stages'][i-1]['id']}"))
    for p in st["mirror"]:
        if "--fresh" not in sys.argv and ("Conf", p) not in pos:
            continue  # already installed
        assert ("Conf", p) in pos, f"{p} not installed"
        assert pos[("Conf", p)] > prev, f"{p} configured before previous stage"
        if i == 1:
            assert pos[("Inst", p)] > prev, f"{p} unpacked before base"
print("ORDER OK")
