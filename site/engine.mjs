// The page's side of worker.mjs: starts it, asks it for work and decodes the audio it needs.
import { toWav } from "./audio.mjs";

/** An error with the tool's full output in detail, as PipelineError in cdlc/pipeline.py. */
export const failure = (message, detail) => Object.assign(new Error(message), { detail });

export class Engine {
  #worker = new Worker(new URL("./worker.mjs", import.meta.url), { type: "module" });
  #calls = new Map();
  #failed = null;

  constructor() {
    this.#worker.onerror = e => this.#fail(failure(e.message || "The tools could not be loaded. Check the connection and reload the page."));
    this.#worker.onmessage = ({ data }) => data.op === "decode" ? this.#decode(data) : this.#answer(data);
  }

  /** Runs one of the operations of worker.mjs. onEvent receives its { type: "step" | "log", … }. */
  call(op, args = {}, onEvent = () => {}) {
    if (this.#failed) return Promise.reject(this.#failed);
    const id = this.#calls.size ? Math.max(...this.#calls.keys()) + 1 : 1;
    return new Promise((resolve, reject) => {
      this.#calls.set(id, { resolve, reject, onEvent });
      this.#worker.postMessage({ id, op, args });
    });
  }

  /** The tools could not be loaded, or the engine was stopped: another one is needed. */
  get failed() { return this.#failed !== null; }

  /** Ends the worker, which is what gives the memory back. Whatever it was doing fails with error. */
  stop(error = failure("Stopped")) {
    this.#worker.terminate();
    this.#fail(error);
  }

  #fail(error) {
    this.#failed = error;
    for (const { reject } of this.#calls.values()) reject(error);
    this.#calls.clear();
  }

  #answer({ id, event, result, error, detail, fatal }) {
    if (fatal) return this.stop(failure(error, detail));
    const call = this.#calls.get(id);
    if (!call) return;
    if (event) return call.onEvent(event);
    this.#calls.delete(id);
    error ? call.reject(failure(error, detail)) : call.resolve(result);
  }

  async #decode({ data, pad, port }) {
    try {
      const wav = await toWav(data.buffer, pad);
      port.postMessage({ wav }, [wav.buffer]);
    } catch (e) {
      port.postMessage({ error: e.message || String(e) });
    }
  }
}
