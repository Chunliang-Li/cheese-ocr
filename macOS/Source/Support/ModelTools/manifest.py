import hashlib,json
from pathlib import Path
folder=Path("Resources/Models/Layout")
with open("Support/SHA256SUMS") as f:
    previous=[s for s in f if "Models/Layout" not in s]
with open("Support/SHA256SUMS","w") as f:
    f.writelines(previous)
    hashes={}
    for p in sorted(folder.glob("*.onnx")):
        h=hashlib.sha256()
        with p.open("rb") as g:
            for b in iter(lambda:g.read(1024*1024),b""):h.update(b)
        hashes[p.stem]=h.hexdigest()
        f.write(h.hexdigest()+"  "+str(p)+"\n")
    assert len(hashes)==6
    (folder/"checksums.json").write_text(json.dumps(hashes,indent=2))
