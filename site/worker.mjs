// Everything the local version uses, in WebAssembly: cdlc/ in Python (Pyodide), RsBuild (.NET) and the .wem encoder
// (C). It makes one song at most: RsBuild numbers the phrases from where the last song ended, and closing the worker
// is what returns the memory.
import { loadPyodide } from "./pyodide/pyodide.mjs";
import { dotnet } from "./rsbuild/dotnet.js";
import createEncoder from "./encoder/encode.mjs";

const ROOT = "/cdlc-app";       // cdlc/, assets/ and build/, in .NET's file system; Python sees the same one

// The first ones are Pyodide's own; build.sh downloads them all
const PACKAGES = ["scikit-learn", "soxr", "msgpack", "decorator", "lazy-loader", "typing-extensions",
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

const download = async path => {
  const response = await fetch(new URL(path, import.meta.url));
  if (!response.ok) throw new Error(`Could not download ${path} (${response.status}). Reload the page.`);
  return response.arrayBuffer();
};

/** Asks the page to decode an audio file: workers have no decodeAudioData. */
const decodeInPage = (data, pad) => new Promise((resolve, reject) => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = ({ data: { wav, error } }) => { port1.close(); wav ? resolve(wav) : reject(new Error(error)); };
  postMessage({ op: "decode", data, pad, port: port2 }, [data.buffer, port2]);
});

/** What browser.py asks for, with paths of the shared file system. */
const hostFunctions = ({ Host, fs }, encoderUrl) => ({
  async decode(src, dst, pad) {
    fs.writeFile(dst, await decodeInPage(fs.readFile(src).slice(), pad));
  },
  async rsbuild(args) {
    const code = await Host.Run(args);
    return { code, out: Host.Output(), err: Host.Errors() };
  },
  async encode(wav, ogg) {
    const errors = [];
    const encoder = await createEncoder({ locateFile: () => encoderUrl, printErr: line => errors.push(line) });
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

/** A read-only file of the user's PC in .NET's file system, read as it is asked for: the CDLC of a game take gigabytes. */
function mountFile(fs, path, file) {
  const CHUNK = 1 << 20, reader = new FileReaderSync();
  let start = -1, chunk;
  fs.writeFile(path, "");
  const { node } = fs.lookupPath(path);
  node.usedBytes = file.size;
  node.stream_ops = { ...node.stream_ops, read(stream, buffer, offset, length, position) {
    let done = 0;
    while (done < length && position + done < file.size) {
      const at = position + done, first = at - at % CHUNK;
      if (first !== start) {
        chunk = new Uint8Array(reader.readAsArrayBuffer(file.slice(first, first + CHUNK)));
        start = first;
      }
      const part = chunk.subarray(at - first, at - first + length - done);
      buffer.set(part, offset + done);
      done += part.length;
    }
    return done;
  } };
}

async function load() {
  if (!("Suspending" in WebAssembly)) throw new Error("This browser cannot make songs: it has no JSPI (WebAssembly.Suspending). Use a recent Chrome, Edge or Firefox.");
  // The encoder too, although it is the last one used: a song must not fail at the end because the connection is gone
  const [rsbuild, python, source, encoder] = await Promise.all([
    loadRsBuild(), loadPython(), download("./cdlc.zip"), download("./encoder/encode.wasm")]);
  const { fs } = rsbuild;
  for (const folder of ["uploads", "dlc", "build"]) fs.mkdirTree(`${ROOT}/${folder}`);
  python.FS.mkdirTree(ROOT);
  python.FS.mount(python.FS.filesystems.PROXYFS, { root: ROOT, fs }, ROOT);
  python.unpackArchive(source, "zip", { extractDir: ROOT });
  python.runPython(`import sys; sys.path[:0] = ["${ROOT}", "${ROOT}/py"]`);
  const browser = python.pyimport("browser");
  browser.install(hostFunctions(rsbuild, URL.createObjectURL(new Blob([encoder], { type: "application/wasm" }))));

  const upload = async file => {
    if (!file) return undefined;
    const path = `${ROOT}/uploads/${file.name.replaceAll("/", "_")}`;
    fs.writeFile(path, new Uint8Array(await file.arrayBuffer()));
    return path;
  };
  /** Calls a function of browser.py, which returns { error, detail } if it fails with a message for the user. */
  const call = async (name, ...args) => {
    const result = await browser.run.callPromising(name, python.toPy(args));
    if (result.error) throw Object.assign(new Error(result.error), { detail: result.detail });
    return result;
  };
  /** Files of a folder, { relative path: bytes }. */
  const read = (folder, paths) => Object.fromEntries(paths.map(path => [path, fs.readFile(`${folder}/${path}`)]));
  /** Empty files with the names in the game's dlc/ folder: a new package takes the version after them. */
  const nameVersions = names => { for (const name of names) fs.writeFile(`${ROOT}/dlc/${name}`, ""); };

  return {
    /** Tab (File) → its tracks and the automatic choice. */
    async inspect({ tab }) {
      return call("inspect", await upload(tab));
    },
    /** Tab, audio and cover (File) → the song. options: those of BuildOptions in cdlc/pipeline.py. */
    async build({ tab, audio, cover, options, names, tones }, emit) {
      nameVersions(names);
      if (tones) python.unpackArchive(await tones.arrayBuffer(), "zip", { extractDir: ROOT + "/build/tones" });
      const song = await call("build", await upload(tab), await upload(audio), await upload(cover), options,
        (type, text, n) => emit(type === "step" ? { type, title: text, n } : { type, line: text }));
      return { ...song, files: read(song.folder, song.files) };
    },
    /** A song made before ({ path: Blob }) → the same one with the cover iTunes has now. */
    async cover({ name, files, names }) {
      nameVersions(names);
      const folder = `${ROOT}/build/${name}`;
      fs.mkdirTree(folder + "/pkg");
      for (const [path, blob] of Object.entries(files)) fs.writeFile(`${folder}/${path}`, new Uint8Array(await blob.arrayBuffer()));
      const song = await call("refresh_cover", folder);
      return { ...song, files: read(folder, song.files) };
    },
    /** The game's packages (File) → a .zip with their tones. */
    async tones({ files }) {
      files.forEach((file, i) => {        // each in a folder of its own: two can have the same name
        fs.mkdirTree(`${ROOT}/dlc/${i}`);
        mountFile(fs, `${ROOT}/dlc/${i}/${file.name}`, file);
      });
      const { zip, ...found } = await call("tones");
      return { ...found, files: read(ROOT, [zip]) };
    },
  };
}

const operations = load();
operations.catch(e => postMessage({ fatal: true, error: e.message || String(e), detail: e.stack }));

onmessage = async ({ data: { id, op, args } }) => {
  const ready = await operations.catch(() => null);
  if (!ready) return;
  try {
    const result = await ready[op](args, event => postMessage({ id, event }));
    postMessage({ id, result }, Object.values(result.files ?? {}).map(bytes => bytes.buffer));
  } catch (e) {
    postMessage({ id, error: e.message || String(e), detail: e.detail ?? e.stack });
  }
};
