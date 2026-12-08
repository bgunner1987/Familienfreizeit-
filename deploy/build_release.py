#!/usr/bin/env python3
"""Deterministic manual ZIPs plus independently checked short iPhone parts (update of an installed 0.4.0/0.5.x)."""

import argparse
import base64
import hashlib
import io
import json
import lzma
from pathlib import Path, PurePosixPath
import stat
import textwrap
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
TOP = "familienfreizeit-bedienpaket-v" + VERSION
INSTALLED = "familienfreizeit-bedienpaket-v0.4.0"
SKIP = {
    "__pycache__",
    ".venv",
    ".venv-check",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "data",
    "secrets",
    "backups",
    ".git",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source_files():
    files = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if any(p in SKIP or p.startswith(".venv") for p in rel.parts) or path.suffix == ".pyc":
            continue
        if path.is_symlink():
            raise ValueError("Keine Symlinks im Release: " + str(rel))
        if path.is_file() and path.name not in {"INSTALL_STATE.json", ".env", "service_secret"}:
            files.append((rel, path.read_bytes()))
    return files


def archive(files, compression=zipfile.ZIP_DEFLATED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files):
            info = zipfile.ZipInfo(str(name), date_time=(2026, 11, 28, 0, 0, 0))
            info.compress_type = compression
            info.external_attr = (stat.S_IFREG | (0o755 if str(name).endswith(".sh") else 0o644)) << 16
            z.writestr(info, data)
    return buf.getvalue()


def pi_starters(data):
    packed = lzma.compress(data, preset=6)
    chunks = [packed[i : i + 19000] for i in range(0, len(packed), 19000)]
    manifest = [{"bytes": len(x), "sha": sha(x)} for x in chunks]
    scripts = []
    for n, chunk in enumerate(chunks, 1):
        code = f'''# UPDATE {VERSION} – Teil {n} von {len(chunks)} – Server-Pi als user, ohne sudo. Ganzen Block einzeln kopieren.
# Erst der letzte Teil aktualisiert ~/{INSTALLED} (Sicherung, Neubau, automatische Rücknahme bei Fehler).
python3 -B - <<'FF_PI_TEIL_{n}_ENDE'
import base64,fcntl,hashlib,io,json,lzma,os,stat,subprocess,sys,tempfile,zipfile
from pathlib import Path,PurePosixPath
if os.geteuid()==0:raise SystemExit("Auf dem Server-Pi als user ohne sudo starten.")
if sys.version_info<(3,11):raise SystemExit("Python 3.11+ erforderlich; keine Hostpakete installiert.")
META={manifest!r}
NUMBER={n}
PAYLOAD="""{textwrap.fill(base64.b64encode(chunk).decode(), 100)}"""
def digest(body):return hashlib.sha256(body).hexdigest()
data=base64.b64decode("".join(PAYLOAD.split()),validate=True)
if len(data)!=META[NUMBER-1]["bytes"] or digest(data)!=META[NUMBER-1]["sha"]:raise SystemExit("Teil abgeschnitten/verändert; nichts ausgeführt.")
home=Path.home()
stage=home/".familienfreizeit-bedienung-update-transfer"
if stage.is_symlink():raise SystemExit("Unsicherer Transferpfad; Abbruch.")
stage.mkdir(mode=0o700,exist_ok=True)
if stage.stat().st_uid!=os.getuid():raise SystemExit("Transferordner gehört anderem Benutzer.")
lockpath=stage/"transfer.lock"
if lockpath.is_symlink():raise SystemExit("Unsicherer Transferlock.")
with lockpath.open("a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    part=stage/(str(NUMBER)+".part")
    if part.is_symlink():raise SystemExit("Unsicherer Teilpfad.")
    fd,name=tempfile.mkstemp(dir=stage,prefix="part-")
    with os.fdopen(fd,"wb") as out:os.fchmod(out.fileno(),0o600);out.write(data)
    os.replace(name,part)
    print("Teil",NUMBER,"von",len(META),"vollständig gespeichert und SHA256 geprüft.",flush=True)
    if NUMBER!=len(META):raise SystemExit(0)
    blocks=[]
    for index,expected in enumerate(META,1):
        path=stage/(str(index)+".part")
        if path.is_symlink() or not path.is_file():raise SystemExit("Teil fehlt: "+str(index))
        body=path.read_bytes()
        if len(body)!=expected["bytes"] or digest(body)!=expected["sha"]:raise SystemExit("Teil erneut kopieren: "+str(index))
        blocks.append(body)
    decoder=lzma.LZMADecompressor(memlimit=64*1024*1024)
    raw=decoder.decompress(b"".join(blocks),max_length=20*1024*1024)
    if not decoder.eof or decoder.unused_data or digest(raw)!={sha(data)!r}:raise SystemExit("Gesamtpaket nicht korrekt; Abbruch.")
    unpack=home/".familienfreizeit-update"
    if unpack.is_symlink():raise SystemExit("Unsicherer Entpackpfad.")
    unpack.mkdir(mode=0o700,exist_ok=True)
    target=unpack/{TOP!r}
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        infos=package.infolist()
        if len(infos)>500 or sum(i.file_size for i in infos)>30*1024*1024 or package.testzip():raise SystemExit("Archivprüfung fehlgeschlagen.")
        for info in infos:
            path=PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts or "\\\\" in info.filename or path.parts[0]!={TOP!r} or not stat.S_ISREG(info.external_attr>>16):raise SystemExit("Unsicherer Archivpfad.")
        if target.is_symlink():raise SystemExit("Unsicheres Entpackziel.")
        if target.exists():
            import shutil
            shutil.rmtree(target)
        if True:
            with tempfile.TemporaryDirectory(prefix=".ff-unpack-",dir=unpack) as temp:
                temporary=Path(temp)
                for info in infos:
                    path=temporary.joinpath(*PurePosixPath(info.filename).parts)
                    path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
                    path.write_bytes(package.read(info));path.chmod(0o755 if path.suffix==".sh" else 0o644)
                (temporary/{TOP!r}).rename(target)
    print("ZIP-CRC und Gesamt-SHA256 geprüft. Entpackt nach:",target,flush=True)
if os.environ.get("FF_EXTRACT_ONLY")=="1":raise SystemExit(0)
subprocess.run([sys.executable,"-B",str(target/"deploy/update_pi.py"),"--apply"],cwd=target,check=True)
print("Zur Rückgabe ohne Secret: python3",home/{INSTALLED!r}/"deploy/report.py",flush=True)
FF_PI_TEIL_{n}_ENDE
'''
        scripts.append(code)
    return scripts


def ha_starter(data, *, configuration_paths=("/homeassistant", "/config")):
    return f'''# HOME ASSISTANT TERMINAL – Familienfreizeit {VERSION}. Python 3 erforderlich.
# Sichert die bisherige Integration und kopiert die neue. HA-Neustart anschließend über HA-UI.
python3 -B - <<'FF_HA_ENDE'
import base64,hashlib,io,lzma,stat,subprocess,sys,tempfile,zipfile
from pathlib import Path,PurePosixPath
candidates=[Path(p) for p in {list(configuration_paths)!r}]
cfg=next((p for p in candidates if not p.is_symlink() and (p/"configuration.yaml").is_file()),None)
if cfg is None:raise SystemExit("HA-Ordner hier nicht gefunden. Bitte die letzte Meldung zurückgeben; nichts geändert.")
print("HA-Ordner gefunden:",cfg,flush=True)
data=base64.b64decode("".join("""{textwrap.fill(base64.b64encode(lzma.compress(data)).decode(), 100)}""".split()),validate=True)
decoder=lzma.LZMADecompressor(memlimit=64*1024*1024)
data=decoder.decompress(data,max_length=2_000_000)
if not decoder.eof or decoder.unused_data or hashlib.sha256(data).hexdigest()!={sha(data)!r}:raise SystemExit("Paket abgeschnitten/verändert; Abbruch.")
with zipfile.ZipFile(io.BytesIO(data)) as package,tempfile.TemporaryDirectory(prefix="ff-ha-") as folder:
    if len(package.infolist())>100 or sum(i.file_size for i in package.infolist())>2_000_000 or package.testzip():raise SystemExit("Archivprüfung fehlgeschlagen.")
    for info in package.infolist():
        path=PurePosixPath(info.filename)
        if path.is_absolute() or ".." in path.parts or "\\\\" in info.filename or not stat.S_ISREG(info.external_attr>>16):raise SystemExit("Unsicherer Archivpfad.")
        dest=Path(folder).joinpath(*path.parts);dest.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
        dest.write_bytes(package.read(info));dest.chmod(0o644)
    subprocess.run([sys.executable,str(Path(folder)/"deploy/install_ha.py"),"--config",str(cfg),"--apply"],check=True)
print("Integration {VERSION} kopiert. Jetzt HA über Einstellungen neu starten, danach Browser/App neu laden.")
FF_HA_ENDE
'''


def build(destination):
    destination.mkdir(parents=True, exist_ok=True)
    files = source_files()
    pi_dirs = {"backend"}
    pi_deploy = {"install_pi.py", "manage.py", "report.py", "compose.yaml", "update_pi.py"}
    common = {
        "README.md",
        "INSTALLATION.md",
        "TESTBERICHT.md",
        "PLAN.md",
        "LICENSE",
        "CHANGELOG.md",
        "VERSION",
        "install_pi.sh",
        ".gitignore",
        "UPDATE.md",
    }
    pi_files = [
        (PurePosixPath(TOP) / str(path), data)
        for path, data in files
        if path.parts[0] in pi_dirs
        or str(path) in common
        or (path.parts[0] == "deploy" and path.name in pi_deploy)
        or (
            str(path)
            in {
                "docs/BETRIEB.md",
                "docs/ARCHITEKTUR.md",
                "docs/QUELLEN.md",
                "docs/QUELLENFIX1_20261118.md",
                "examples/.env.example",
            }
        )
    ]
    ha_files = [
        (PurePosixPath(str(path)), data)
        for path, data in files
        if path.parts[0] == "custom_components" or str(path) in {"deploy/install_ha.py", "INSTALLATION.md", "UPDATE.md"}
    ]
    values = {
        f"familienfreizeit-komplett-v{VERSION}.zip": archive(
            [(PurePosixPath("familienfreizeit") / str(path), data) for path, data in files]
        ),
        f"familienfreizeit-raspberry-pi-v{VERSION}.zip": archive(pi_files, compression=zipfile.ZIP_STORED),
        f"familienfreizeit-home-assistant-v{VERSION}.zip": archive(ha_files, compression=zipfile.ZIP_STORED),
    }
    for name, data in values.items():
        (destination / name).write_bytes(data)
    starters = pi_starters(values[f"familienfreizeit-raspberry-pi-v{VERSION}.zip"])
    for obsolete in destination.glob("START_PI_UPDATE_*_Teil_*.txt"):
        obsolete.unlink()
    for n, text in enumerate(starters, 1):
        (destination / f"START_PI_UPDATE_{VERSION}_Teil_{n}_von_{len(starters)}.txt").write_text(text)
    (destination / f"START_HA_{VERSION}_iPhone.txt").write_text(
        ha_starter(values[f"familienfreizeit-home-assistant-v{VERSION}.zip"])
    )
    for name in ["UPDATE.md", "CHANGELOG.md", "TESTBERICHT.md"]:
        (destination / name).write_bytes((ROOT / name).read_bytes())
    (destination / "QUICKSTART.txt").write_text(
        "UPDATE auf " + VERSION + " (Daten, Bewertungen und Einstellungen bleiben erhalten)\n\n1. Raspberry Pi: START_PI_UPDATE-Teile nacheinander im Pi-Terminal einfügen (als user, ohne sudo).\n   Alternativ: ZIP entpacken und python3 deploy/update_pi.py --apply ausführen.\n   Der letzte Teil sichert Code und Daten, baut den Dienst neu und nimmt bei Fehler alles zurück.\n2. Home Assistant: HACS (GitHub) oder START_HA_iPhone im HA-Terminal einfügen (oder custom_components/familienfreizeit aus dem HA-ZIP kopieren).\n3. HA über Einstellungen neu starten, danach Browser/Companion-App komplett neu laden.\n4. Im Familienfreizeit-Panel einmal 'Neu prüfen' drücken (holt Samstag UND Sonntag).\n"
    )
    records = []
    for name, data in values.items():
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            bad = z.testzip()
            if bad:
                raise ValueError("ZIP CRC fehlgeschlagen: " + bad)
            records.append(
                {"file": name, "bytes": len(data), "files": len(z.infolist()), "crc": "ok", "sha256": sha(data)}
            )
    (destination / f"ARCHIVPRUEFUNG_{VERSION}.json").write_text(
        json.dumps({"version": VERSION, "archives": records}, ensure_ascii=False, indent=2) + "\n"
    )
    checks = [
        f"{sha(p.read_bytes())}  {p.name}"
        for p in sorted(destination.iterdir())
        if p.is_file() and p.name != f"SHA256SUMS_{VERSION}.txt"
    ]
    (destination / f"SHA256SUMS_{VERSION}.txt").write_text("\n".join(checks) + "\n")
    return records, len(starters)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    records, count = build(args.destination.resolve())
    print(json.dumps({"archives": records, "pi_parts": count}, ensure_ascii=False, indent=2))
