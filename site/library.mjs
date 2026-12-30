// What the page keeps in the browser (IndexedDB): the songs made, the tones and the game's folder.

const request = r => new Promise((resolve, reject) => { r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error); });

const database = (() => {
  const open = indexedDB.open("cdlc", 1);
  open.onupgradeneeded = () => {
    open.result.createObjectStore("songs", { keyPath: "name" });
    open.result.createObjectStore("settings");
  };
  return request(open);
})();

const run = async (store, mode, action) => {
  const transaction = (await database).transaction(store, mode);
  const done = new Promise((resolve, reject) => {
    transaction.oncomplete = resolve;
    transaction.onabort = () => reject(transaction.error);      // the disk quota is only checked at the end
  });
  const result = await request(action(transaction.objectStore(store)));
  await done;
  return result;
};

/** Songs: { name, artist, title, psarc, version, built, warnings, meta, deployed, files: { path: Blob } }. */
export const songs = {
  all: () => run("songs", "readonly", s => s.getAll()),
  get: name => run("songs", "readonly", s => s.get(name)),
  put: song => run("songs", "readwrite", s => s.put(song)),
  remove: name => run("songs", "readwrite", s => s.delete(name)),
};

export const settings = {
  get: key => run("settings", "readonly", s => s.get(key)),
  put: (key, value) => run("settings", "readwrite", s => s.put(value, key)),
  remove: key => run("settings", "readwrite", s => s.delete(key)),
};
