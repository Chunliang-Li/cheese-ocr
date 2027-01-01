"""Build a single-file local reading copy from exactly the embedded articles and pictures."""
import base64
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
ui = root / "desktop/ui"
manual = ui / "manual"
output = root / "使用教程.html"
source = (ui / "help.html").read_text(encoding="utf8")
head, body = source.split("<body>", 1)
body = body.split("</body>", 1)[0]
head = head.split('<link rel="stylesheet"', 1)[0]

def encode(data):
    return base64.b64encode(data).decode("ascii")

def digest(s):
    return "'sha256-" + encode(hashlib.sha256(s.encode("utf8")).digest()) + "'"

def content(name):
    data = (manual / name).read_text(encoding="utf8")
    assert "</script" not in data.lower() and "</style" not in data.lower()
    return data

images = {p.stem: "data:image/png;base64," + encode(p.read_bytes()) for p in sorted(manual.glob("*.png"))}
assert len(images) == 7
css = content("book.css")
js = "\n".join(content(name+".js") for name in ("scan", "proof", "extras", "book"))
src = '"manual/" + a.id + ".png"'
assert js.count(src) == 1
js = js.replace(src, "plates[a.id]").replace("  const pictures = {", "  const plates = " + json.dumps(images) + ";\n  const pictures = {")
policy = ("default-src 'none'; img-src data:; style-src " + digest(css) + "; script-src " + digest(js)
          + "; base-uri 'none'; form-action 'none'")
page = head + '<meta http-equiv="Content-Security-Policy" content="' + policy + '">\n'
page += "<style>" + css + "</style>\n</head>\n<body>" + body + "<script>" + js + "</script>\n</body>\n</html>\n"
assert "__TAURI__" not in page and "<script src" not in page and chr(0x56d7) not in page
if output.exists():
    assert output.read_bytes() == page.encode("utf8"), "Refusing to overwrite an existing export"
else:
    with output.open("xb") as f:
        f.write(page.encode("utf8"))
print("HTML", output.stat().st_size, sorted(images))
