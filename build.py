#!/usr/bin/env python3
"""Mirror the packages in packages.json into docs/ as an APT repo.

Order is enforced through dependencies: every mirrored package depends on the
meta package of the previous stage, so apt must configure that stage first.
Only control data is rewritten; each package's data archive is kept as is.
"""
import bz2, gzip, hashlib, io, json, lzma, re, subprocess, sys, tarfile, tempfile, time
import urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs"
STATE = OUT / "state.json"
ARCH = "iphoneos-arm"
KILL = re.compile(rb"^[ \t]*killall\b[^\n]*\b(?:SpringBoard|backboardd)\b[^\n]*", re.M)
# Standard Cydia/Sileo protocol: ask the package manager to respring when done.
FINISH = (b'if [ -n "$CYDIA" ]; then set -- $CYDIA; '
          b'[ "$2" -ge 1 ] && echo "finish:restart" >&"$1"; fi; true')


def fetch(url):
    err = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "apt-mirror"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except OSError as e:
            err = e
            time.sleep(2 * (i + 1))
    raise err


def parse(text):
    """Parse control stanzas into dicts, dropping empty fields."""
    for block in re.split(r"\n[ \t]*\n", text.replace("\r", "")):
        d, key = {}, None
        for line in block.split("\n"):
            if line[:1] in (" ", "\t") and key:
                d[key] += "\n" + line
            elif ":" in line:
                key, v = line.split(":", 1)
                key = "-".join(p[:1].upper() + p[1:] for p in key.strip().split("-"))
                d[key] = v.strip()
        d = {k: v for k, v in d.items() if v}
        if "Package" in d:
            yield d


def fmt(d):
    first = ["Package", "Name", "Version", "Architecture"]
    keys = [k for k in first if k in d] + [k for k in d if k not in first]
    return "".join(f"{k}: {d[k]}\n" for k in keys)


def newer(a, b):
    return subprocess.run(["dpkg", "--compare-versions", a, "gt", b]).returncode == 0


def ar_read(raw):
    if raw[:8] != b"!<arch>\n":
        raise ValueError("not a .deb file")
    pos, out = 8, []
    while pos + 60 <= len(raw):
        h = raw[pos:pos + 60]
        size = int(h[48:58])
        body = raw[pos + 60:pos + 60 + size]
        if h[58:60] != b"`\n" or len(body) != size:
            raise ValueError("truncated .deb file")
        out.append((h[:16].decode().strip().rstrip("/"), body))
        pos += 60 + size + size % 2
    return out


def ar_write(members):
    out = b"!<arch>\n"
    for name, body in members:
        out += f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n".encode()
        out += body + b"\n" * (len(body) % 2)
    return out


def control_files(raw):
    name, body = next(m for m in ar_read(raw) if m[0].startswith("control.tar"))
    if name.endswith(".zst"):  # not supported by tarfile before Python 3.14
        with tempfile.NamedTemporaryFile(suffix=".deb") as f:
            f.write(raw)
            f.flush()
            body = subprocess.run(["dpkg-deb", "--ctrl-tarfile", f.name],
                                  check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as t:
        return {Path(m.name).name: t.extractfile(m).read() for m in t if m.isfile()}


def control_tar(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as t:
        for name in sorted(files):
            ti = tarfile.TarInfo("./" + name)
            ti.size = len(files[name])
            ti.mode = 0o755 if re.fullmatch(r"(pre|post)(inst|rm)|config", name) else 0o644
            ti.uname, ti.gname = "root", "wheel"
            t.addfile(ti, io.BytesIO(files[name]))
    return gzip.compress(buf.getvalue(), mtime=0)


def add_dep(ctl, field, dep):
    ctl[field] = f"{ctl[field]}, {dep}" if ctl.get(field) else dep


def repack(raw, cfg, stage_i):
    files = control_files(raw)
    ctl = next(parse(files["control"].decode("utf-8", "replace")))
    if ctl.get("Architecture") not in (ARCH, "all"):
        raise ValueError(f"unexpected architecture {ctl.get('Architecture')}")
    ctl["Version"] += cfg["revision"]
    ctl.setdefault("Maintainer", "Unknown <unknown@localhost>")
    prev = f"{cfg['prefix']}.{cfg['stages'][stage_i - 1]['id']}"
    # Base must be fully working before any tweak is even unpacked.
    # Keep curl out of base: Procursus' libcurl4 depends on itself, and apt
    # aborts (MaxLoopCount) when that cycle is reachable from a Pre-Depends.
    add_dep(ctl, "Pre-Depends" if stage_i == 1 else "Depends", prev)
    files["control"] = fmt(ctl).encode()
    # Killing SpringBoard mid-install kills the package manager with it.
    for s in ("preinst", "postinst", "prerm", "postrm"):
        if s in files:
            files[s] = KILL.sub(lambda _: FINISH, files[s])
    members = [("control.tar.gz", control_tar(files)) if n.startswith("control.tar")
               else (n, b) for n, b in ar_read(raw)]
    return ar_write(members)


def meta(cfg, i):
    st = cfg["stages"][i]
    deps = st["system"] + st["mirror"]
    if i:
        # Versioned, so upgrading the top package alone pulls every stage along.
        deps = [f"{cfg['prefix']}.{cfg['stages'][i - 1]['id']} (>= {cfg['meta_version']})"] + deps
    ctl = {
        "Package": f"{cfg['prefix']}.{st['id']}", "Name": st["name"],
        "Version": cfg["meta_version"], "Architecture": ARCH,
        "Section": "AIO", "Maintainer": cfg["maintainer"], "Author": cfg["maintainer"],
        "Depends": ", ".join(deps),
        "Description": "Cai du bo theo dung thu tu. Chi can chon goi 'AIO - Cai tat ca'.",
    }
    empty = io.BytesIO()
    with tarfile.open(fileobj=empty, mode="w", format=tarfile.GNU_FORMAT):
        pass
    return ctl["Package"], ar_write([
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", control_tar({"control": fmt(ctl).encode()})),
        ("data.tar.gz", gzip.compress(empty.getvalue(), mtime=0))])


def best_upstream(indexes, name):
    best = None
    for base, stanzas in indexes:
        for s in stanzas:
            if s["Package"] == name and "Filename" in s and s.get("Architecture", ARCH) in (ARCH, "all") and (
                    best is None or newer(s["Version"], best[1]["Version"])):
                best = (base, s)
    return best


def dep_groups(ctl):
    """Yield each dependency as the list of its alternative package names."""
    for field in ("Pre-Depends", "Depends"):
        for group in ctl.get(field, "").split(","):
            names = [a.split("(")[0].strip() for a in group.split("|") if a.strip()]
            if names:
                yield names


def unresolved(stanzas, bootstrap):
    """Dependencies neither in this repo nor in the jailbreak bootstrap.

    Zebra does not read the default palera1n sources, so the repo must be
    self-contained.
    """
    have = set(bootstrap)
    for s in stanzas:
        have.add(s["Package"])
        have.update(p.split("(")[0].strip() for p in s.get("Provides", "").split(","))
    return [f"{s['Package']} needs {' | '.join(g)}" for s in stanzas
            for g in dep_groups(s) if not have.intersection(g)]


def digest(s):
    return s.get("SHA256") or s.get("MD5sum") or s.get("MD5Sum")


def sync_vendor(cfg, state, warn):
    """Copy default-source packages unmodified, one source at a time.

    A source is updated completely or not at all, because packages such as
    openssh-* require exactly matching versions of each other.
    """
    for v in cfg.get("vendor", []):
        try:
            idx = [(v["base"], list(parse(fetch(v["index"]).decode("utf-8", "replace"))))]
            new = {}
            for name in v["packages"]:
                found = best_upstream(idx, name)
                if not found:
                    raise ValueError(f"{name} not in index")
                s, old = found[1], state.get(name)
                if old and newer(old["version"], s["Version"]):
                    raise ValueError(f"{name} went back to {s['Version']}")
                if old and old["version"] == s["Version"] and (OUT / old["file"]).exists():
                    continue
                url = urllib.parse.urljoin(v["base"], s["Filename"])
                if not url.startswith(v["base"]):
                    raise ValueError(f"file outside source: {url}")
                raw, want = fetch(url), digest(s)
                algo = {64: hashlib.sha256, 32: hashlib.md5}.get(len(want or ""))
                if not algo or algo(raw).hexdigest() != want:
                    raise ValueError(f"{name} checksum mismatch")
                # The index can differ from the file: trust the file's own control data.
                got = next(parse(control_files(raw)["control"].decode("utf-8", "replace")))
                if (got["Package"], got["Version"]) != (name, s["Version"]):
                    raise ValueError(f"{name}: file contains {got['Package']} {got['Version']}")
                if got.get("Architecture") not in (ARCH, "all"):
                    raise ValueError(f"{name}: unexpected architecture {got.get('Architecture')}")
                missing = unresolved([got], cfg["bootstrap"] + [p for x in cfg["vendor"] for p in x["packages"]]
                                     + [p for st in cfg["stages"] for p in st["mirror"]] + ["mobilesubstrate"])
                if missing:
                    raise ValueError(f"new dependency, add it to packages.json: {missing}")
                safe = re.sub(r"[^A-Za-z0-9.+~-]", "_", s["Version"])
                new[name] = (f"debs/{name}_{safe}.deb", raw, s["Version"], want)
        except Exception as e:
            warn(f"{v['index']}: {e}, keeping previous copies")
            continue
        for name, (file, raw, version, want) in new.items():
            (OUT / file).write_bytes(raw)
            print(f"{name}: {state[name]['version'] if name in state else 'new'} -> {version}")
            state[name] = {"version": version, "file": file, "index_md5": want,
                           "upstream_sha256": hashlib.sha256(raw).hexdigest()}


def sync(cfg, state, warn):
    """Update state/debs from upstream. Any failure keeps the previous copy."""
    indexes = []
    for base in cfg["upstreams"]:
        try:
            stanzas = list(parse(fetch(base + "Packages").decode("utf-8", "replace")))
            if not stanzas:
                raise ValueError("empty index")
            indexes.append((base, stanzas))
        except Exception as e:
            warn(f"{base}: {e}")
    for i, st in enumerate(cfg["stages"]):
        for name in st["mirror"]:
            old = state.get(name)
            found = best_upstream(indexes, name)
            if not found:
                warn(f"{name}: not in upstream index, keeping previous copy")
                continue
            base, s = found
            # The published filename embeds revision and stage, so a config
            # change also triggers a rebuild.
            safe = re.sub(r"[^A-Za-z0-9.+~-]", "_", s["Version"])
            file = f"debs/{name}_{safe}{cfg['revision']}_s{i}.deb"
            if old and newer(old["version"], s["Version"]):
                warn(f"{name}: upstream went back to {s['Version']}, keeping {old['version']}")
                continue
            if old and old["version"] == s["Version"]:
                if s.get("MD5sum", s.get("MD5Sum")) != old["index_md5"]:
                    warn(f"{name}: upstream changed {s['Version']} without a new version, keeping ours")
                    continue
                if old["file"] == file and (OUT / file).exists():
                    continue
            try:
                url = urllib.parse.urljoin(base, s["Filename"])
                if not url.startswith(base):
                    raise ValueError(f"file outside source: {url}")
                raw = fetch(url)
                md5 = s.get("MD5sum", s.get("MD5Sum"))
                if "Size" in s and int(s["Size"]) != len(raw):
                    raise ValueError("size mismatch")
                if md5 and len(md5) == 32 and md5 != hashlib.md5(raw).hexdigest():
                    raise ValueError("md5 mismatch")
                got = next(parse(control_files(raw)["control"].decode("utf-8", "replace")))
                if got["Package"] != name:
                    raise ValueError(f"contains {got['Package']}")
                data = repack(raw, cfg, i)
            except Exception as e:
                warn(f"{name} {s['Version']}: {e}, keeping previous copy")
                continue
            (OUT / file).write_bytes(data)
            print(f"{name}: {old['version'] if old else 'new'} -> {s['Version']}")
            state[name] = {"version": s["Version"], "file": file, "index_md5": md5,
                           "upstream_sha256": hashlib.sha256(raw).hexdigest()}


def index(cfg, state):
    wanted = [n for st in cfg["stages"] for n in st["mirror"]]
    wanted += [n for v in cfg.get("vendor", []) for n in v["packages"]]
    missing = [n for n in wanted if n not in state]
    if missing:
        sys.exit(f"missing packages, refusing to publish: {missing}")
    for n in set(state) - set(wanted):
        del state[n]
    files = [state[n]["file"] for n in wanted]
    for i in range(len(cfg["stages"])):
        name, data = meta(cfg, i)
        file = f"debs/{name}_{cfg['meta_version']}.deb"
        (OUT / file).write_bytes(data)
        files.append(file)
    for p in (OUT / "debs").glob("*.deb"):
        if f"debs/{p.name}" not in files:
            p.unlink()
    stanzas, ctls = [], []
    for file in files:
        raw = (OUT / file).read_bytes()
        ctl = next(parse(control_files(raw)["control"].decode("utf-8", "replace")))
        ctl.update({"Filename": "./" + file, "Size": str(len(raw)),
                    "MD5sum": hashlib.md5(raw).hexdigest(),
                    "SHA256": hashlib.sha256(raw).hexdigest()})
        stanzas.append(fmt(ctl))
        ctls.append(ctl)
    for m in unresolved(ctls, cfg.get("bootstrap", [])):
        print(f"::warning::Zebra cannot resolve: {m}")
    text = "\n".join(stanzas).encode()
    variants = {"Packages": text, "Packages.gz": gzip.compress(text, mtime=0),
                "Packages.bz2": bz2.compress(text), "Packages.xz": lzma.compress(text)}
    rel = ("Origin: 2winios AIO\nLabel: 2winios AIO\nSuite: stable\nVersion: 1.0\n"
           f"Codename: ios\nArchitectures: {ARCH}\nComponents: main\n"
           "Description: Bo cai all-in-one ca nhan\n")
    for title, algo in (("MD5Sum", "md5"), ("SHA256", "sha256")):
        rel += title + ":\n" + "".join(
            f" {hashlib.new(algo, d).hexdigest()} {len(d)} {n}\n" for n, d in variants.items())
    for n, d in variants.items():
        (OUT / n).write_bytes(d)
    # Only refresh Date when something changed, so idle runs make no commit.
    path = OUT / "Release"
    old = path.read_text() if path.exists() else ""
    if not old.startswith("Date: ") or old.split("\n", 1)[1] != rel:
        date = time.strftime("%a, %d %b %Y %H:%M:%S UTC", time.gmtime())
        path.write_text(f"Date: {date}\n{rel}")


def main():
    cfg = json.loads((ROOT / "packages.json").read_text())
    (OUT / "debs").mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    warn = lambda m: print(f"::warning::{m}")
    sync_vendor(cfg, state, warn)
    sync(cfg, state, warn)
    index(cfg, state)
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
