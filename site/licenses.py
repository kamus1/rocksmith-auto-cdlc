"""Writes the page's licenses.html: what the page includes that others made, each with its version, source and license.

    python3 licenses.py <built page>

It looks at the files that are published, so a new library appears on its own; one whose license is not known stops the
build. The texts that the packages do not carry are in licenses/."""

import html
import json
import pathlib
import re
import sys
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PYODIDE = "https://github.com/pyodide/pyodide"


def text(name: str) -> str:
    return (HERE / "licenses" / name).read_text(encoding="utf-8-sig")


def of(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def mine() -> list:
    encoder = ROOT / "external" / "wem-encoder"
    net = "https://github.com/iminashi/Rocksmith2014.NET"
    return [
        ("rocksmith-auto-cdlc", "", "MIT", "https://github.com/kamus1/rocksmith-auto-cdlc", "This page.", [of(ROOT / "LICENSE")]),
        ("Rocksmith2014.NET", "", "MIT", net, "Packaging and dynamic difficulty, with small changes so that it runs in a browser "
         "(src/RsBuild.Core/rocksmith2014-net.patch). The default cover comes from its tests.",
         [of(ROOT / "external" / "Rocksmith2014.NET" / "LICENSE")]),
        ("wem-encoder", "", "MIT, with aoTuV, libogg and ww2ogg's codebooks (BSD-3-Clause)", "https://github.com/kamus1/wem-encoder",
         "The game's audio format.", [of(encoder / "LICENSE"), of(encoder / "THIRD_PARTY.md")]),
    ]


def python(folder: pathlib.Path) -> list:
    info = json.loads((folder / "pyodide-lock.json").read_text())["info"]
    version = re.search(r'="(\d{3,}\.\d+\.\d+)"', (folder / "pyodide.mjs").read_text(encoding="utf-8"))
    version = version[1] if version else sys.exit("Pyodide's version is not in pyodide.mjs")
    found = [
        ("Pyodide", version, "MPL-2.0", f"{PYODIDE}/tree/{version}", "Python for the browser, unmodified. Its source code is in that link.",
         [text("MPL-2.0.txt")]),
        ("Python", info["python"], "PSF-2.0", f"https://github.com/python/cpython/tree/v{info['python']}",
         "Inside Pyodide, with the libraries that its license lists.", [text("python.txt")]),
        ("bzip2, Zstandard, liblzma and SQLite", "", "bzip2-1.0.6, BSD-3-Clause, 0BSD and public domain", PYODIDE,
         "Inside Pyodide. liblzma and SQLite ask for no notice.", [text("bzip2.txt"), text("zstd.txt")]),
        ("Emscripten, musl and LLVM's C++ library", "", "MIT, MIT and Apache-2.0 with LLVM exception", "https://github.com/emscripten-core/emscripten",
         "Inside all the WebAssembly programs of the page.", [text("emscripten.txt"), text("musl.txt"), text("llvm.txt")]),
    ]
    more = {"scipy": [text("scipy-bundled.txt"), "OpenBLAS (scipy.libs/libopenblas.so)\n\n" + text("openblas.txt")],
            "msgpack": [text("Apache-2.0.txt")]}
    names = {"soxr": "LGPL-2.1-or-later", "scipy": "BSD-3-Clause, with other libraries"}
    notes = {"soxr": "Sample rate conversion (python-soxr and libsoxr), unmodified, in a file of its own that can be replaced: "
                     "pyodide/soxr-*.whl. Its source code is in that link and the build recipe in github.com/pyodide/pyodide-recipes."}
    links = {"soxr": "https://github.com/dofuuz/python-soxr/tree/v{}"}
    for wheel in sorted(folder.glob("*.whl")):
        with zipfile.ZipFile(wheel) as z:
            metadata = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
            fields = z.read(metadata).decode().split("\n\n")[0]
            field = lambda name: (re.search(rf"^{name}: (.+)$", fields, re.M) or ["", ""])[1]  # noqa: B023, E731
            licenses = [n for n in z.namelist() if re.search(r"licen[sc]e|copying|notice", n.lower()) and not n.endswith((".py", "/"))]
            if not licenses:
                sys.exit(f"{wheel.name} has no license inside")
            name, release = field("Name"), field("Version")
            files = [z.read(n).decode("utf-8", "replace") for n in licenses]
        links_to = re.findall(r"^(?:Project-URL: [^,]+, |Home-page: )(https?://\S+)", fields, re.M)
        github = next((u for u in links_to if re.fullmatch(r"https://github\.com/[^/]+/[^/]+/?", u)), None)
        found.append((name, release, names.get(name) or field("License-Expression") or field("License"),
                      links[name].format(release) if name in links else github or f"https://pypi.org/project/{name}/{release}/",
                      notes.get(name, ""), files + more.get(name, [])))
    return found


def dotnet(folder: pathlib.Path) -> list:
    assets = ROOT / "src" / "RsBuild.Wasm" / "obj" / "project.assets.json"
    if not assets.exists():
        sys.exit("Build RsBuild first: sh site/build.sh")
    assets = json.loads(assets.read_text())
    roots = [pathlib.Path(p) for p in assets["packageFolders"]]
    shipped = {re.sub(r"(\.[a-z0-9]{10})?\.wasm$", "", f.name) for f in folder.glob("*.wasm")}

    def package(path: str) -> pathlib.Path:
        return next((r / path for r in roots if (r / path).is_dir()), None) or sys.exit(f"The NuGet package {path} is not in {roots}: build RsBuild again")

    runtime = next(d for f in assets["project"]["frameworks"].values() for d in f["downloadDependencies"] if "Runtime.Mono" in d["name"])
    version = re.search(r"[\d.]+", runtime["version"])[0]
    files = package(f"{runtime['name'].lower()}/{version}")
    found = [(".NET", version, "MIT, with other libraries", f"https://github.com/dotnet/dotnet/tree/v{version}", "The runtime and its libraries.",
              [of(files / "LICENSE.TXT"), of(files / "THIRD-PARTY-NOTICES.TXT")])]
    known = {"MIT": "MIT.txt", "BSD-3-Clause": "BSD-3-Clause.txt", "Apache-2.0": "Apache-2.0.txt", "MPL-2.0": "MPL-2.0.txt", "MS-PL": "MS-PL.txt"}
    notes = {"AlphaTab": "Reads the Guitar Pro tabs. Unmodified; its source code is in that link.",
             "Magick.NET-Q8-x64": "Only its .NET part: ImageMagick itself is not in the page."}
    links = {"AlphaTab": "https://github.com/CoderLine/alphaTab/tree/v{}", "NVorbis": "https://github.com/NVorbis/NVorbis"}
    for key, library in sorted(assets["libraries"].items(), key=lambda item: item[0].lower()):
        if library["type"] != "package":
            continue
        name, release = key.split("/")
        if not shipped & {pathlib.PurePath(f).stem for f in library["files"] if f.endswith(".dll") and f.startswith(("lib/", "runtimes/"))}:
            continue
        files = package(library["path"])
        spec = of(next(files.glob("*.nuspec")))
        field = lambda tag: html.unescape((re.search(rf"<{tag}\b[^>]*>([^<]*)</{tag}>", spec) or ["", ""])[1])  # noqa: B023, E731
        kind, value = (re.search(r'<license type="(\w+)">([^<]+)<', spec) or sys.exit(f"{key} does not say its license")).groups()
        texts = [of(files / f) for f in library["files"] if re.search(r"^(licen[sc]e|third)[^/]*$", f.lower())]
        if kind == "expression":
            if value not in known:
                sys.exit(f"{key}: add the text of {value} to site/licenses/")
            if not any(re.search(r"^licen[sc]e", f.lower()) for f in library["files"]):
                holder = field("copyright") or f"Copyright (c) {field('authors')}"
                generic = text(known[value])
                texts.insert(0, re.sub(r"Copyright \(c\) <year>.*", lambda _: holder, generic) if "<year>" in generic else f"{holder}\n\n{generic}")  # noqa: B023
        elif not texts:
            sys.exit(f"{key} has no license inside")
        found.append((name, release, value if kind == "expression" else "MIT" if "Permission is hereby granted, free of charge" in texts[0] else "see its text",
                      links.get(name, field("projectUrl") or f"https://www.nuget.org/packages/{name}/{release}").format(release), notes.get(name, ""), texts))
    return found


def section(title: str, parts: list) -> str:
    grouped = {}            # the packages of one project have the same texts: once is enough
    for part in parts:
        grouped.setdefault(tuple(part[5]) + part[2:3], []).append(part)
    rows = []
    for same in grouped.values():
        names = ", ".join(f'<a href="{html.escape(url)}">{html.escape(name)}</a> {html.escape(version)}'.strip() for name, version, _, url, _, _ in same)
        notes = " ".join(dict.fromkeys(note for *_, note, _ in same if note))
        texts = "\n\n\n".join(t.replace("\r\n", "\n").strip() for t in same[0][5])
        rows.append(f'<div class="card"><p><strong>{names}</strong></p><p class="muted small">{html.escape(f"{same[0][2]}. {notes}".strip())}</p>'
                    f'<details class="log"><summary>License</summary><pre>{html.escape(texts)}</pre></details></div>')
    return f"<h2>{title}</h2>\n" + "\n".join(rows)


def main(out: pathlib.Path) -> None:
    body = "\n".join([section("The tool", mine()), section("Python", python(out / "pyodide")), section(".NET", dotnet(out / "rsbuild"))])
    (out / "licenses.html").write_text(f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Licenses · CDLC Generator</title>
<link rel="stylesheet" href="./style.css">
<style>h2 {{ margin: 32px 0 12px; }} .card {{ margin-bottom: 12px; }} a {{ color: inherit; }}</style>
</head>
<body>
<main>
<div class="page-head"><h1>Licenses</h1>
<p class="muted">What this page includes that others made. Everything is free software and its source code is in each link.</p></div>
{body}
</main>
</body>
</html>
""", encoding="utf-8")
    print(f"licenses.html: {body.count('<details')} licenses")


main(pathlib.Path(sys.argv[1]).resolve())
