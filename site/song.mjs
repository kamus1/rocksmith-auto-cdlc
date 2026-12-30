// Makes songs from the page: starts a worker for each one and decodes the audio it asks for.
import { toWav } from "./audio.mjs";

/** File → { name, data } for the worker. */
const read = async file => file && { name: file.name, data: await file.arrayBuffer() };

/**
 * Tab and audio (File; audio is optional if the tab has its own) → the finished song.
 * options: those of BuildOptions in cdlc/pipeline.py. onEvent receives { type: "step" | "log", text, step }.
 * Returns { song, stop }: a promise with { name, data, report, warnings, tracks, tone, meta }, and how to cancel it.
 */
export function makeSong({ tab, audio, options = {}, onEvent = () => {} }) {
  const worker = new Worker(new URL("./worker.mjs", import.meta.url), { type: "module" });
  const song = new Promise((resolve, reject) => {
    worker.onerror = e => reject(new Error(e.message || "The song's worker could not start"));
    worker.onmessage = async ({ data: message }) => {
      if (message.type === "decode") {
        const { data, pad, port } = message;
        try {
          const wav = await toWav(data.buffer, pad);
          port.postMessage({ wav }, [wav.buffer]);
        } catch (e) {
          port.postMessage({ error: e.message || String(e) });
        }
      } else if (message.type === "done") resolve(message);
      else if (message.type === "error") reject(Object.assign(new Error(message.message), { detail: message.detail }));
      else onEvent(message);
    };
    Promise.all([read(tab), read(audio)]).then(([tab, audio]) => worker.postMessage({ tab, audio, options })).catch(reject);
  }).finally(() => worker.terminate());
  return { song, stop: () => worker.terminate() };
}
