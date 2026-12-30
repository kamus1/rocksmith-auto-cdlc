// The game's dlc/ folder, in the browsers that let a page write in a folder (Chrome and Edge). They refuse some:
// Program Files on Windows, where Steam puts the game by default. There, the songs are downloaded.
import { settings } from "./library.mjs";

export const supported = "showDirectoryPicker" in window;

let handle = supported ? await settings.get("dlc").catch(() => undefined) : undefined;

export const name = () => handle?.name;
export const allowed = async () => (await handle?.queryPermission({ mode: "readwrite" })) === "granted";
/** Asks for the permission again, which ends with the visit. Only works right after a click. */
export const ask = async () => await allowed() || (await handle?.requestPermission({ mode: "readwrite" })) === "granted";

export async function choose() {
  const chosen = await showDirectoryPicker({ id: "dlc", mode: "readwrite" });
  let looksRight = chosen.name.toLowerCase() === "dlc";
  if (!looksRight) for await (const file of chosen.keys()) if (file.endsWith(".psarc")) { looksRight = true; break; }
  if (!looksRight) throw new Error("This does not look like the Rocksmith 2014 dlc folder (it is not named dlc and has no .psarc files).");
  await settings.put("dlc", handle = chosen);
}

export async function forget() {
  await settings.remove("dlc");
  handle = undefined;
}

/** Names of the packages in the folder, or null without permission to look. */
export async function packages() {
  if (!await allowed()) return null;
  const names = [];
  try {
    for await (const file of handle.keys()) if (file.endsWith(".psarc")) names.push(file);
  } catch {         // moved or deleted
    return null;
  }
  return names;
}

export const version = file => Number(/_v(\d+)_p\.psarc$/.exec(file)?.[1] ?? 0);
const song = file => file.replace(/_v\d+_p\.psarc$/, "");
/** The newest version of a package among some names. */
export const newest = (file, names) => names.filter(n => version(n) && song(n) === song(file))
  .sort((a, b) => version(b) - version(a))[0];

/**
 * Copies a package with a new version number and deletes the previous ones, as deploy() in cdlc/pipeline.py: the game
 * does not read again a file replaced under the same name. Returns the name it got.
 */
export async function deploy(file, blob, onLog = () => {}) {
  const old = (await packages() ?? []).filter(n => version(n) && song(n) === song(file));
  const target = `${song(file)}_v${Math.max(version(file), ...old.map(n => version(n) + 1))}_p.psarc`;
  try {
    const writer = await (await handle.getFileHandle(target, { create: true })).createWritable();
    await writer.write(blob);
    await writer.close();               // only now does the file have its content
  } catch (e) {
    await handle.removeEntry(target).catch(() => {});
    throw e;
  }
  for (const n of old) await handle.removeEntry(n).catch(e => onLog(`Could not delete ${n} (${e.message}); delete it with the game closed.`));
  return target;
}

/** The game's packages (File), to read their tones: from the folder chosen or, without one, from the one picked now. */
export async function files() {
  const isPackage = file => file.name.endsWith("_p.psarc");
  if (handle && await ask()) {
    const found = [];
    const walk = async folder => {
      for await (const entry of folder.values()) entry.kind === "directory" ? await walk(entry) : found.push(await entry.getFile());
    };
    await walk(handle);
    return found.filter(isPackage);
  }
  const input = Object.assign(document.createElement("input"), { type: "file", webkitdirectory: true });
  return new Promise((resolve, reject) => {
    input.onchange = () => resolve([...input.files].filter(isPackage));
    input.oncancel = () => reject(new Error("No folder chosen."));
    input.click();
  });
}
