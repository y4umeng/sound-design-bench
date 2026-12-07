// Minimal browser runtime around the libpd-wasm AudioWorklet
// (https://github.com/hyrfilm/libpd-wasm, BSD-3-Clause).
//
// The vendored worklet is a single self-contained file that embeds libpd compiled to
// WebAssembly. We talk to it with its small postMessage protocol directly, which keeps
// this site free of bundlers/build steps.

const WORKLET_URL = new URL('../../../vendor/libpd-wasm/libpd-worklet.js', import.meta.url).href;
const modules = new WeakMap();

export class PdEngine {
  /** @param {AudioContext} ctx */
  static async create(ctx) {
    if (!modules.has(ctx)) modules.set(ctx, ctx.audioWorklet.addModule(WORKLET_URL));
    await modules.get(ctx);
    const node = new AudioWorkletNode(ctx, 'libpd', { numberOfInputs: 0, outputChannelCount: [2] });
    const pd = new PdEngine(ctx, node);
    await pd._waitFor('ready');
    return pd;
  }

  constructor(ctx, node) {
    this.ctx = ctx;
    this.node = node;
    this.printHandlers = new Set();
    this.subscribers = new Map();
    this._waiters = [];
    node.port.onmessage = (e) => this._onMessage(e.data);
  }

  _waitFor(type, timeoutMs = 15000) {
    return new Promise((resolve, reject) => {
      const w = { type, resolve, reject };
      w.timer = setTimeout(() => {
        this._waiters = this._waiters.filter((x) => x !== w);
        reject(new Error(`libpd: timed out waiting for ${type}`));
      }, timeoutMs);
      this._waiters.push(w);
    });
  }

  _onMessage(data) {
    if (!data || typeof data !== 'object') return;
    if (data.type === 'print' && typeof data.text === 'string') {
      for (const h of this.printHandlers) h(data.text);
      return;
    }
    if (data.type === 'error') {
      const err = new Error(data.message || 'Pd error');
      for (const h of this.printHandlers) h(`error: ${err.message}\n`);
      for (const w of this._waiters.splice(0)) {
        clearTimeout(w.timer);
        w.reject(err);
      }
      return;
    }
    const w = this._waiters.find((x) => x.type === data.type);
    if (w) {
      this._waiters = this._waiters.filter((x) => x !== w);
      clearTimeout(w.timer);
      if (data.type === 'patch-opened' && !data.ok) w.reject(new Error('Pd could not open the patch'));
      else w.resolve(data);
      if (data.type === 'patch-opened') for (const name of this.subscribers.keys()) this.node.port.postMessage({ type: 'bind', receiver: name });
      return;
    }
    if (typeof data.receiver === 'string' && data.type?.startsWith('recv-')) {
      const cbs = this.subscribers.get(data.receiver);
      if (cbs) for (const cb of cbs) cb(data);
    }
  }

  /**
   * Load (or reload, resetting all DSP state) a set of patch files.
   * @param {Record<string,string>} files  relative path -> .pd source
   * @param {string} entry                  file to open
   */
  async load(files, entry) {
    const list = Object.entries(files).map(([path, content]) => ({ path, content }));
    const done = this._waitFor('patch-opened');
    this.node.port.postMessage({ type: 'load', files: list, openPath: entry });
    await done;
  }

  closePatch() {
    this.node.port.postMessage({ type: 'close-patch' });
  }

  sendBang(name) {
    this.node.port.postMessage({ type: 'bang', receiver: name });
  }

  sendFloat(name, value) {
    this.node.port.postMessage({ type: 'float', receiver: name, value });
  }

  sendList(name, values) {
    this.node.port.postMessage({ type: 'list', receiver: name, values: [...values] });
  }

  sendMessage(name, selector, values = []) {
    this.node.port.postMessage({ type: 'message', receiver: name, selector, values: [...values] });
  }

  onPrint(cb) {
    this.printHandlers.add(cb);
    return () => this.printHandlers.delete(cb);
  }

  subscribe(name, cb) {
    let set = this.subscribers.get(name);
    if (!set) {
      set = new Set();
      this.subscribers.set(name, set);
      this.node.port.postMessage({ type: 'bind', receiver: name });
    }
    set.add(cb);
    return () => set.delete(cb);
  }
}
