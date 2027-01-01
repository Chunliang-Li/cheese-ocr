"""Build the two-repository Windows install index from verified release archives (no network)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

PROJECT = "Chunliang-Li/cheese-ocr"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def stream_order(seven, archive):
    # -xOf emits payloads in 7z member order, NOT alphabetical path order.
    text = subprocess.check_output([seven, "l", "-slt", "-sccUTF-8", str(archive)]).decode("utf-8").replace("\r", "")
    for block in text.split("\n\n"):
        row = dict(l.split(" = ", 1) for l in block.splitlines() if " = " in l)
        if row.get("Attributes") == "A":
            yield row["Path"].replace(chr(92), "/"), int(row["Size"])


def build(src, archives, template, seven, version):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:[.](?:0|[1-9][0-9]{0,5})){2}", version):
        raise ValueError("Bad version")
    feed = json.loads(template.read_bytes())
    if (feed["project"], feed["schema_version"], feed["channel"], feed["full_release"]["tag"]) != (PROJECT, 1, "stable", "v" + version):
        raise ValueError("Feed does not describe this release")
    plan = {"protocol": 1, "version": version, "project": PROJECT}
    channel = {"protocol": 1}
    for edition in ("CPU", "GPU"):
        data = json.loads((src / "variants" / edition / "files.json").read_bytes())
        stem = f"cheese-ocr-v{version}-Windows-x64-{edition}"
        if edition == "CPU":
            parts = [archives / (stem + ".zip")]
            with zipfile.ZipFile(parts[0]) as z:
                members = [(i.filename, i.file_size) for i in z.infolist()]
        else:
            parts = sorted(archives.glob(stem + ".7z.[0-9][0-9][0-9]"))
            if not 2 <= len(parts) <= 12 or [p.suffix for p in parts] != [f".{i:03d}" for i in range(1, len(parts)+1)]:
                raise ValueError("GPU volumes missing")
            members = list(stream_order(seven, parts[0]))
        files = []
        for name, size in members:
            rel = name.removeprefix(edition + "/")
            if rel == name or rel not in data or data[rel][0] != size:
                raise ValueError("Archive differs from runtime: " + name)
            files.append({"path": rel, "size": size, "sha256": data.pop(rel)[1]})
        if data:
            raise ValueError("Incomplete archive")
        volumes = [{"size": p.stat().st_size, "sha256": sha(p)} for p in parts]
        plan[edition.lower()] = {"parts": volumes, "files": files}
        channel[edition.lower() + "_bytes"] = sum(v["size"] for v in volumes)
    raw = json.dumps(plan, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    channel["sha256"] = hashlib.sha256(raw).hexdigest()
    feed["full_release"]["windows"] = channel
    return raw, json.dumps(feed, indent=2, ensure_ascii=False).encode("utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--archives", type=Path, required=True)
    p.add_argument("--template", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seven", required=True)
    p.add_argument("--version", required=True)
    args = p.parse_args()
    plan, feed = build(args.source, args.archives, args.template, args.seven, args.version)
    args.out.mkdir(exist_ok=False)
    (args.out / "Windows-Install.json").write_bytes(plan)
    (args.out / "manifest.json").write_bytes(feed)