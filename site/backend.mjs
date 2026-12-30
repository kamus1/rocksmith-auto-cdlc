// What cdlc/web/app.py does for the local version, inside the page: the same interface (cdlc/web/static) asks this
// module instead of a server. The songs are kept in the browser (library.mjs) and nothing is sent anywhere.
import { Engine, failure } from "./engine.mjs";
import { settings, songs } from "./library.mjs";
import * as folder from "./folder.mjs";

const tabs = new Map();                 // upload id → File
const downloads = new Map();            // songs that did not fit in the browser's storage: only until the page closes
let engine = null;                      // loaded and with no song made yet
let job = null;                         // one at a time (memory)

/** The page is told while the tools load: the first time they have to be downloaded. */
export const loading = { onchange: () => {} };

function idleEngine() {
  if (!engine || engine.failed) engine = new Engine();
  return engine;
}

function start(kind, work) {
  if (job && !job.finished) throw failure("A job is already running; wait for it to finish.");
  const started = performance.now(), events = [], followers = new Set();
  const emit = event => {
    event = { ...event, t: Math.round((performance.now() - started) / 100) / 10 };
    events.push(event);
    followers.forEach(f => f(event));
  };
  const own = job = { id: String(started), kind, finished: false, stopped: false,
    follow(f) { events.forEach(f); followers.add(f); } };
  work(emit, own)
    .then(result => ({ type: "done", result }), e => own.stopped ? { type: "stopped" } : { type: "error", message: e.message, detail: e.detail ?? e.stack })
    .then(last => { own.finished = true; emit(last); });
  return { job_id: own.id };
}

/** The versions made so far, in the game and here: the next package takes the one after them. Without a folder chosen,
 *  the game's are the ones seen when its tones were scanned. */
const knownVersions = async () => [...await folder.packages() ?? (await settings.get("tones"))?.packages ?? [], ...(await songs.all()).flatMap(s => [s.psarc, s.deployed ?? []].flat())];

const blobs = files => Object.fromEntries(Object.entries(files).map(([path, data]) => [path, new Blob([data])]));
const baseName = path => path.split("/").pop();

async function build(form) {
  const tab = tabs.get(form.get("upload_id")), text = name => (form.get(name) ?? "").trim();
  if (!tab) throw failure("The upload no longer exists; choose the files again.");
  const track = name => /^\d+$/.test(text(name)) ? { [name]: Number(text(name)) } : {};
  if (text("year") && !/^\d+$/.test(text("year"))) throw failure("Invalid year");
  const combo = text("combo");
  const options = { ...track("lead"), ...track("rhythm"), ...track("bass"),
    no_rhythm: text("rhythm") === "none", no_bass: text("bass") === "none",
    combo: !["", "none"].includes(combo), ...(/^\d+$/.test(combo) ? { combo_with: Number(combo) } : {}),
    lookup: form.get("lookup") === "true" };
  for (const name of ["artist", "title", "album", "variant", "tone"]) if (text(name)) options[name] = text(name);
  if (text("year")) options.year = Number(text("year"));
  const copy = form.get("deploy") === "true" && await folder.ask();         // now: it needs the click
  const cover = form.get("cover") ?? undefined, audio = form.get("audio");

  return start("build", async (emit, own) => {
    emit({ type: "step", n: 0, of: 5, title: "Loading the tools" });
    const tools = own.engine = idleEngine();
    engine = null;                      // one song per engine
    try {
      const made = await tools.call("build", { tab, audio, cover, options, names: await knownVersions(),
        tones: (await settings.get("tones"))?.zip }, event => emit({ of: 5, ...event }));
      emit({ type: "step", n: 5, of: 5, title: copy ? "Copying to the game" : "Saving in My songs" });
      return await keep(made, copy, line => emit({ type: "log", line }));
    } finally {
      tools.stop();
    }
  });
}

/** Keeps a new song in My songs and, with copy, puts it in the game too. */
async function keep({ name, psarc, files, meta, tracks, tone, warnings }, copy, onLog) {
  const song = { name, artist: meta.artist, title: meta.title, psarc: baseName(psarc), version: folder.version(psarc), path: psarc,
    built: Date.now() / 1000, warnings, deployed: null, files: blobs(files) };
  if (copy) {
    song.deployed = await folder.deploy(song.psarc, song.files[psarc], onLog)
      .catch(e => { onLog(`Could not copy it to the game: ${e.message}`); return null; });
    song.version = Math.max(song.version, folder.version(song.deployed ?? ""));
  }
  downloads.delete(name);
  try {
    await songs.put(song);
    navigator.storage?.persist?.();     // else the browser may clear it when the disk fills up
  } catch (e) {
    downloads.set(name, song);
    onLog(`The song does not fit in the browser's storage (${e?.message ?? "no space"}): download it before closing the page.`);
  }
  return { name, meta, tracks, tone, warnings, version: song.version, deployed: song.deployed, psarc: song.psarc };
}

const songNamed = async name => {
  const song = downloads.get(name) ?? await songs.get(name);
  if (!song) throw failure("Unknown song");
  return song;
};

const covers = new Map();               // object URLs of the last list
async function listSongs() {
  covers.forEach(url => URL.revokeObjectURL(url));
  covers.clear();
  const inGame = await folder.packages();
  const all = [...downloads.values(), ...(await songs.all()).filter(s => !downloads.has(s.name))];
  return all.sort((a, b) => b.built - a.built).map(({ files, ...song }) => {
    if (files["cover.jpg"]) covers.set(song.name, URL.createObjectURL(files["cover.jpg"]));
    return { ...song, deployed: inGame ? folder.newest(song.psarc, inGame) ?? null : song.deployed,
      cover: covers.get(song.name), report: "pkg/report.md" in files };
  });
}

async function copyToGame(name) {
  const song = await songNamed(name);
  if (!folder.name()) await folder.choose();
  if (!await folder.ask()) throw failure("The browser has no permission to use the game folder.");
  const log = [];
  song.deployed = await folder.deploy(song.psarc, song.files[song.path], line => log.push(line));
  song.version = folder.version(song.deployed);
  if (!downloads.has(name)) await songs.put(song);
  return { deployed: song.deployed, log };
}

async function findCover(name) {
  if (job && !job.finished) throw failure("A job is running; wait for it to finish.");
  const song = await songNamed(name);
  const inGame = await folder.allowed() && folder.newest(song.psarc, await folder.packages() ?? []);
  const { [song.path]: _, ...files } = song.files;
  const tools = new Engine();
  try {
    const found = await tools.call("cover", { name, files, names: await knownVersions() });
    Object.assign(song, { files: blobs(found.files), path: found.psarc, psarc: baseName(found.psarc), version: folder.version(found.psarc) });
    if (inGame) {
      song.deployed = await folder.deploy(song.psarc, song.files[song.path]);
      song.version = folder.version(song.deployed);
    }
    await songs.put(song);
    return { album: found.album, year: found.year, deployed: inGame ? song.deployed : null };
  } finally {
    tools.stop();
  }
}

async function scanTones() {
  if (job && !job.finished) throw failure("A job is already running; wait for it to finish.");
  const files = await folder.files();
  if (!files.length) throw failure("There are no .psarc files in that folder.");
  return start("tones", async (emit, own) => {
    emit({ type: "step", n: 0, of: 0, title: `Extracting tones from ${files.length} packages${files.length > 300 ? " (it can take a few minutes)" : ""}` });
    const tools = own.engine = new Engine();
    try {
      const { files: [zip], total, categories, log } = await tools.call("tones", { files }).then(r => ({ ...r, files: Object.values(r.files) }));
      emit({ type: "log", line: log });
      await settings.put("tones", { zip: new Blob([zip]), total, categories, packages: files.map(f => f.name) });
      return { total };
    } finally {
      tools.stop();
    }
  });
}

const tones = async () => {
  const { total = 0, categories = {} } = await settings.get("tones") ?? {};
  return { total, categories };
};

async function status() {
  const { total } = await tones(), memory = navigator.deviceMemory;          // in GB; only Chrome and Edge say it
  return { busy_job: null, checks: [
    { key: "browser", ok: "Suspending" in WebAssembly, value: "can make songs", help: "This browser cannot make songs. Use a recent Chrome, Edge or Firefox." },
    { key: "memory", ok: !(memory < 4), value: "a song takes 1 to 2.5 GB while it is made", help: `This device has ${memory} GB and a song takes 1 to 2.5 GB while it is made.` },
    { key: "dlc", ok: true, value: folder.name() ?? "none chosen: the songs are downloaded" },
    { key: "tones", ok: total > 0, value: total, help: "None yet: a generic tone is used." }] };
}

const routes = [
  ["GET", /^\/api\/status$/, status],
  ["GET", /^\/api\/tones$/, tones],
  ["GET", /^\/api\/config$/, async () => ({ dlc_dir_ok: true, default_dlc_dir: "",
    dlc_dir: folder.name() ? `To the folder chosen in Settings (${folder.name()}).` : "Choose the game folder in Settings first. Until then, the song is downloaded." })],
  ["GET", /^\/api\/songs$/, listSongs],
  ["GET", /^\/api\/songs\/([^/]+)\/report$/, async name => (await songNamed(name)).files["pkg/report.md"].text()],
  ["GET", /^\/api\/jobs\/current$/, async () => ({ id: null })],
  ["POST", /^\/api\/inspect$/, async form => {
    const tab = form.get("tab"), id = crypto.randomUUID();
    if (!engine || engine.failed) loading.onchange(tab);
    const found = await idleEngine().call("inspect", { tab });
    tabs.set(id, tab);
    return { upload_id: id, filename: tab.name, ...found };
  }],
  ["POST", /^\/api\/build$/, build],
  ["POST", /^\/api\/songs\/([^/]+)\/deploy$/, copyToGame],
  ["POST", /^\/api\/songs\/([^/]+)\/cover\/lookup$/, findCover],
  ["POST", /^\/api\/tones\/rebuild$/, scanTones],
  ["POST", /^\/api\/jobs\/([^/]+)\/stop$/, async id => {
    if (job?.id !== id || job.finished) throw failure("The job already finished.");
    job.stopped = true;
    job.engine?.stop();
    return { ok: true };
  }],
];

/** The same requests as to the server of the local version. */
export async function api(path, { method = "GET", body } = {}) {
  for (const [verb, pattern, answer] of routes) {
    const match = verb === method && pattern.exec(path);
    if (match) return answer(...match.slice(1).map(decodeURIComponent), body);
  }
  throw failure(`Not found: ${path}`);
}

export const follow = (id, onEvent) => job?.id === id && job.follow(onEvent);

export async function download(name) {
  const song = await songNamed(name), link = document.createElement("a");
  link.href = URL.createObjectURL(song.files[song.path]);
  link.download = song.deployed ?? song.psarc;        // the same version as in the game
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

export async function remove(name) {
  downloads.delete(name);
  await songs.remove(name);
}

export const busy = () => Boolean(job && !job.finished);
export const copies = folder.supported;
