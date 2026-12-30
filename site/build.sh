#!/bin/sh
# Builds the static page into build/site/: any web server can host that folder.
# Needs the .NET 10 SDK, Emscripten (emcc), python3, curl, git and patch.
#   sh build.sh          -> everything
#   sh build.sh --page   -> only the page and the Python side, with RsBuild and the encoder as they were built last
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/build/site"
WHEELS="$ROOT/build/wasm/pyodide"

# Python for the browser and its packages: Pyodide's versions, with the hashes in its own list
python3 -I - "$WHEELS" <<'PY'
import concurrent.futures, hashlib, json, pathlib, sys, urllib.request
folder = pathlib.Path(sys.argv[1])
folder.mkdir(parents=True, exist_ok=True)
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
FILES = {
    PYODIDE + "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
    PYODIDE + "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    PYODIDE + "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    PYODIDE + "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    PYODIDE + "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "https://files.pythonhosted.org/packages/96/14/0b2e4cc8017796dc8f69de740708601832c1e8d5377166eedb4db0a92264/librosa-1.0.0-py3-none-any.whl": "5910a6c0e1b2e494b92758c1615a7acbd0515a2315e138927ba2982f2af88857",
}
PACKAGES = ["scikit-learn", "soxr", "msgpack", "decorator", "lazy-loader", "typing-extensions"]   # worker.mjs

def fetch(url, sha256):
    path = folder / url.rsplit("/", 1)[-1]
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
        if hashlib.sha256(data).hexdigest() != sha256:
            sys.exit(f"{url} does not match its expected sha256")
        path.write_bytes(data)
    return path.name

with concurrent.futures.ThreadPoolExecutor(6) as pool:
    names = set(pool.map(fetch, FILES, FILES.values()))
    lock = json.loads((folder / "pyodide-lock.json").read_text())["packages"]
    wanted, seen = list(PACKAGES), {}
    while wanted:
        name = wanted.pop()
        if name not in seen:
            seen[name] = lock[name]
            wanted += lock[name]["depends"]
    names |= set(pool.map(fetch, [PYODIDE + p["file_name"] for p in seen.values()], [p["sha256"] for p in seen.values()]))
for old in folder.iterdir():
    if old.name not in names:
        old.unlink()
PY

if [ "$1" != "--page" ]; then
    sh "$ROOT/src/RsBuild.Wasm/build.sh"
    sh "$ROOT/external/wem-encoder/build.sh" --wasm
fi

rm -rf "$OUT" && mkdir -p "$OUT/encoder" "$OUT/rsbuild"
cp "$ROOT"/site/*.mjs "$ROOT"/site/_headers "$ROOT"/cdlc/web/static/app.js "$ROOT"/cdlc/web/static/style.css "$OUT/"
# The interface is the local one, with main.mjs to put the browser behind it
sed -e 's|/static/style.css|./style.css|' -e 's|<script src="/static/app.js"></script>|<script type="module" src="./main.mjs"></script>|' \
    "$ROOT/cdlc/web/static/index.html" > "$OUT/index.html"
if grep -n '/static/' "$OUT/index.html" || ! grep -q main.mjs "$OUT/index.html"; then echo "index.html changed: fix the sed above"; exit 1; fi
cp -r "$WHEELS" "$OUT/pyodide"
cp "$ROOT"/build/wasm/rsbuild/wwwroot/_framework/* "$OUT/rsbuild/"
cp "$ROOT"/external/wem-encoder/build/encode.mjs "$ROOT"/external/wem-encoder/build/encode.wasm "$OUT/encoder/"

# The Python side: cdlc/ as it is, with the stand-ins in site/py
python3 -I - "$ROOT" "$OUT/cdlc.zip" <<'PY'
import pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
encoder = root / "external" / "wem-encoder"
files = [*(root / "cdlc").glob("*.py"), *(p for p in (root / "assets").rglob("*") if p.is_file()),
         encoder / "wem.py", encoder / "packed_codebooks_aoTuV_603.bin"]
with zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED) as z:
    for path in files:
        z.write(path, path.relative_to(root))
    for path in (root / "site" / "py").rglob("*.py"):
        z.write(path, path.relative_to(root / "site"))
PY
# What the page includes that others made
python3 -I "$ROOT/site/licenses.py" "$OUT"
du -sh "$OUT"
