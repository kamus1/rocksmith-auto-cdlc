// Makes one song, with everything the local version uses: cdlc/ in Python (Pyodide), RsBuild (.NET) and the .wem
// encoder (C), all in WebAssembly. One worker per song: RsBuild numbers the phrases from where the last song ended,
// and closing the worker is what returns the memory.
import { loadPyodide } from "./pyodide/pyodide.mjs";
import { dotnet } from "./rsbuild/dotnet.js";
import createEncoder from "./encoder/encode.mjs";

const ROOT = "/cdlc-app";       // cdlc/, assets/ and build/, in .NET's file system; Python sees the same one

// The first ones are Pyodide's own; build.sh downloads them all
const PACKAGES = ["scikit-learn", "soundfile", "soxr", "msgpack", "decorator", "lazy-loader", "typing-extensions",
  new URL("./pyodide/librosa-1.0.0-py3-none-any.whl", import.meta.url).href];

const loadRsBuild = async () => {
  const { getAssemblyExports, getConfig, Module } = await dotnet.create();
  const { Host } = await getAssemblyExports(getConfig().mainAssemblyName);
  return { Host, fs: Module.FS };
};

const loadPython = async () => {
  const python = await loadPyodide();
  await python.loadPackage(PACKAGES, { messageCallback: () => {} });
  return python;
};

/** Asks the page to decode an audio file: workers have no decodeAudioData. */
const decodeInPage = (data, pad) => new Promise((resolve, reject) => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = ({ data: { wav, error } }) => { port1.close(); wav ? resolve(wav) : reject(new Error(error)); };
  postMessage({ type: "decode", data, pad, port: port2 }, [data.buffer, port2]);
});

/** What browser.py asks for, with paths of the shared file system. */
const hostFunctions = ({ Host, fs }) => ({
  async decode(src, dst, pad) {
    fs.writeFile(dst, await decodeInPage(fs.readFile(src).slice(), pad));
  },
  async rsbuild(args) {
    const code = await Host.Run(args);
    return { code, out: Host.Output(), err: Host.Errors() };
  },
  async encode(wav, ogg) {
    const errors = [];
    const encoder = await createEncoder({ printErr: line => errors.push(line) });
    encoder.FS.writeFile("/in.wav", fs.readFile(wav));
    if (encoder.callMain(["/in.wav", "/out.ogg"]) !== 0) throw new Error(errors.join("\n") || "The .wem encoder failed");
    fs.writeFile(ogg, encoder.FS.readFile("/out.ogg"));
  },
  async coverPixels(cover, sizes) {
    const image = await createImageBitmap(new Blob([fs.readFile(cover)]));
    for (const size of sizes) {
      const context = new OffscreenCanvas(size, size).getContext("2d");
      context.imageSmoothingQuality = "high";
      context.drawImage(image, 0, 0, size, size);
      fs.writeFile(cover.replace(/\.[^./]*$/, "") + size + ".rgba", new Uint8Array(context.getImageData(0, 0, size, size).data.buffer));
    }
  },
  async download(url, seconds) {
    const response = await fetch(url, { signal: AbortSignal.timeout(seconds * 1000) });
    if (!response.ok) throw new Error(`${response.status} ${url}`);
    return new Uint8Array(await response.arrayBuffer());
  },
});

async function build({ tab, audio, options }) {
  if (!("Suspending" in WebAssembly)) throw new Error("This browser is too old for this page: it has no JSPI (WebAssembly.Suspending).");
  const [rsbuild, python, source] = await Promise.all([
    loadRsBuild(), loadPython(), fetch("./cdlc.zip").then(r => r.arrayBuffer())]);
  const { fs } = rsbuild;
  fs.mkdirTree(ROOT + "/uploads");
  python.FS.mkdirTree(ROOT);
  python.FS.mount(python.FS.filesystems.PROXYFS, { root: ROOT, fs }, ROOT);
  python.unpackArchive(source, "zip", { extractDir: ROOT });
  const upload = file => {
    const path = `${ROOT}/uploads/${file.name.replaceAll("/", "_")}`;
    fs.writeFile(path, new Uint8Array(file.data));
    return path;
  };
  python.runPython(`import sys; sys.path[:0] = ["${ROOT}", "${ROOT}/py"]`);
  const browser = python.pyimport("browser");
  browser.install(hostFunctions(rsbuild));
  const result = await browser.build.callPromising(upload(tab), audio ? upload(audio) : undefined, python.toPy(options),
    (type, text, step) => postMessage({ type, text, step }));
  const { error, detail, ...song } = result.toJs({ dict_converter: Object.fromEntries });
  if (error) throw Object.assign(new Error(error), { detail });
  const data = fs.readFile(song.psarc).slice();
  postMessage({ type: "done", ...song, name: song.psarc.split("/").pop(), report: fs.readFile(song.report, { encoding: "utf8" }), data }, [data.buffer]);
}

onmessage = ({ data }) => build(data).catch(e => postMessage({ type: "error", message: e.message, detail: e.detail ?? e.stack }));
