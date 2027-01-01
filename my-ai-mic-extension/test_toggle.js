// Test harness: stubs minimal DOM + chrome APIs, loads content.js,
// simulates popup toggling micEnabled OFF then ON, and the x close button.
const fs = require("fs");

function makeEl(id) {
  const el = {
    id: id || "",
    style: {},
    children: [],
    dataset: {},
    textContent: "",
    value: "",
    hidden: false,
    disabled: false,
    checked: false,
    _html: "",
    _listeners: {},
    classList: {
      _set: new Set(),
      add(c) { this._set.add(c); },
      remove(c) { this._set.delete(c); },
      toggle(c, on) {
        if (on === undefined) { this._set.has(c) ? this._set.delete(c) : this._set.add(c); }
        else if (on) this._set.add(c);
        else this._set.delete(c);
      },
      contains(c) { return this._set.has(c); },
    },
    addEventListener(type, fn) {
      if (!el._listeners[type]) el._listeners[type] = [];
      el._listeners[type].push(fn);
    },
    removeEventListener(type, fn) {
      if (!el._listeners[type]) return;
      const idx = el._listeners[type].indexOf(fn);
      if (idx >= 0) el._listeners[type].splice(idx, 1);
    },
    dispatchEvent(event) {
      const listeners = el._listeners[event.type] || [];
      listeners.forEach(fn => fn(event));
      return true;
    },
    click() {
      el.dispatchEvent({ type: "click", target: el });
    },
    appendChild(c) { this.children.push(c); c.parentNode = this; if (typeof c.id === "string" && c.id) elements[c.id] = c; return c; },
    remove() {
      if (el.parentNode) {
        const i = el.parentNode.children.indexOf(el);
        if (i >= 0) el.parentNode.children.splice(i, 1);
        el.parentNode = null;
      }
      if (el.id) delete elements[el.id];
    },
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 50 }; },
    offsetWidth: 100, offsetHeight: 50,
    focus() {}, select() {},
    get options() { return this.children.filter((c) => c.tagName === "OPTION"); },
    parentNode: null,
    querySelector(sel) {
      if (sel.startsWith(".")) {
        const cls = sel.slice(1);
        for (const c of this.children) if (c.classList && c.classList.contains(cls)) return c;
      } else if (sel.startsWith("#")) {
        const id = sel.slice(1);
        return elements[id] || null;
      }
      return this.children[0] || null;
    },
    querySelectorAll(sel) {
      const out = [];
      if (sel.startsWith(".")) {
        const cls = sel.slice(1);
        for (const c of this.children) if (c.classList && c.classList.contains(cls)) out.push(c);
      } else if (sel.startsWith("#")) {
        const id = sel.slice(1);
        if (elements[id]) out.push(elements[id]);
      } else {
        out.push(...this.children);
      }
      return out;
    },
  };
  return el;
}

const elements = {};
const body = makeEl("body");
body.children = [];

global.document = {
  body,
  getElementById(id) { return elements[id] || null; },
  querySelector(sel) {
    function walk(node) {
      if (!node) return null;
      if (sel.startsWith(".")) {
        if (node.classList && node.classList.contains(sel.slice(1))) return node;
      } else if (sel.startsWith("#")) {
        if (node.id === sel.slice(1)) return node;
      } else if (node.tagName === sel.toUpperCase()) return node;
      for (const c of node.children) {
        const f = walk(c);
        if (f) return f;
      }
      return null;
    }
    return walk(body);
  },
  querySelectorAll(sel) { return []; },
  createElement(tag) {
    const el = makeEl();
    el.tagName = (tag || "div").toUpperCase();
    return el;
  },
  addEventListener() {},
  removeEventListener() {},
};

// Auto-register elements by id when innerHTML is set
Object.defineProperty(global.document, "createElement", {
  value: function(tag) {
    const el = makeEl();
    el.tagName = (tag || "div").toUpperCase();
    Object.defineProperty(el, "innerHTML", {
      set(html) {
        el._html = html;
        const re = /id="([^"]+)"/g; let m;
        while ((m = re.exec(html))) {
          const child = makeEl(m[1]);
          elements[m[1]] = child;
          el.children.push(child);
        }
        // Create key elements that querySelector looks for
        const clsRe = /class="([^"]+)"/g;
        while ((m = clsRe.exec(html))) {
          const classes = m[1].split(" ");
          const child = makeEl();
          classes.forEach(c => child.classList.add(c));
          el.children.push(child);
        }
        const hdr = makeEl();
        hdr.classList.add("mam-header");
        el.children.push(hdr);
      },
      get() { return el._html || ""; },
    });
    return el;
  },
});

global.window = {
  addEventListener() {}, removeEventListener() {},
  innerWidth: 1920, innerHeight: 1080,
  postMessage() {}, open() {},
  SpeechRecognition: undefined, webkitSpeechRecognition: undefined,
};

global.MediaRecorder = undefined;
global.URL = { createObjectURL() { return "blob:stub"; }, revokeObjectURL() {} };

// Stub missing TTS / recorder / voice-bank functions referenced inside initBar and listeners
global.speakFromInput = () => {};
global.startListenFlow = () => {};
global.stopListening = () => {};
global.refreshVoiceList = () => {};
global.refreshClipList = () => {};
global.downloadZip = () => {};
global.wireUpload = () => {};
global.setSelectedVoice = () => {};
global.refreshVoiceStatus = () => {};
global.updateVbButtons = () => {};

// chrome.storage stub
let storage = { micEnabled: true, lang: "auto", rate: 1.3 };
const storageListeners = [];
global.chrome = {
  runtime: {
    lastError: null,
    sendMessage(msg, cb) { if (cb) cb({ ok: false, error: "stub" }); },
  },
  storage: {
    sync: {
      get(defaultsOrKeys, cb) {
        const out = {};
        const keys = Array.isArray(defaultsOrKeys) ? defaultsOrKeys : Object.keys(defaultsOrKeys || {});
        keys.forEach((k) => {
          out[k] = storage[k] !== undefined ? storage[k] : (defaultsOrKeys[k] !== undefined ? defaultsOrKeys[k] : undefined);
        });
        setTimeout(() => cb(out), 0);
      },
      set(patch, cb) {
        const changes = {};
        Object.keys(patch).forEach((k) => {
          changes[k] = { oldValue: storage[k], newValue: patch[k] };
          storage[k] = patch[k];
        });
        setTimeout(() => {
          storageListeners.forEach((fn) => fn(changes, "sync"));
          if (cb) cb();
        }, 0);
      },
    },
    onChanged: {
      addListener(fn) { storageListeners.push(fn); },
    },
  },
};

function barExists() {
  function walk(node) {
    if (!node) return false;
    if (node.id === "my-ai-mic-bar") return true;
    for (const c of node.children) if (walk(c)) return true;
    return false;
  }
  return walk(body);
}

let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; console.log("PASS  " + name); }
  else { fail++; console.log("FAIL  " + name); }
}

(async () => {
  const src = fs.readFileSync(__dirname + "/content.js", "utf8");
  try { eval(src); } catch (e) {
    console.log("SCRIPT THREW ON LOAD: " + e.message);
    process.exit(1);
  }

  // After initBar creates the bar and its children via innerHTML,
  // register them so querySelector can find them
  const bar = elements["my-ai-mic-bar"];
  if (bar) {
    const addMissingClassElements = () => {
      const clsMap = {
        "mam-header": makeEl(),
        "mam-status": makeEl(),
        "mam-input-row": makeEl(),
        "mam-speak": makeEl(),
        "mam-floor-row": makeEl(),
        "mam-answer-panel": makeEl(),
        "mam-chips-row": makeEl(),
      };
      // These should already be created by content.js innerHTML parsing;
      // make sure they exist in elements map
      if (!elements["mam-header"]) elements["mam-header"] = clsMap["mam-header"];
      if (!elements["mam-status"]) elements["mam-status"] = clsMap["mam-status"];
      if (!elements["mam-input-row"]) elements["mam-input-row"] = clsMap["mam-input-row"];
      if (!elements["mam-speak"]) elements["mam-speak"] = clsMap["mam-speak"];
      if (!elements["mam-floor-row"]) elements["mam-floor-row"] = clsMap["mam-floor-row"];
      if (!elements["mam-answer-panel"]) elements["mam-answer-panel"] = clsMap["mam-answer-panel"];
      if (!elements["mam-chips-row"]) elements["mam-chips-row"] = clsMap["mam-chips-row"];
    };
    addMissingClassElements();
  }

  await new Promise((r) => setTimeout(r, 20)); // let initial storage.get fire

  check("bar exists after load (micEnabled=true)", barExists());

  // toggle OFF via popup-style storage write
  await new Promise((r) => { global.chrome.storage.sync.set({ micEnabled: false }, r); });
  await new Promise((r) => setTimeout(r, 20));
  check("bar removed after toggle OFF", !barExists());

  // toggle ON
  await new Promise((r) => { global.chrome.storage.sync.set({ micEnabled: true }, r); });
  await new Promise((r) => setTimeout(r, 20));
  check("bar re-created after toggle ON", barExists());

  // x close button: handler calls bar.remove() only (does NOT sync storage)
  const closeBtn = elements["mam-close"];
  check("mam-close button exists", !!closeBtn);
  if (closeBtn) closeBtn.click();
  await new Promise((r) => setTimeout(r, 20));
  check("bar removed after x-close (storage unchanged)", !barExists() && storage.micEnabled === true);

  // toggle back ON again (repeatability)
  await new Promise((r) => { global.chrome.storage.sync.set({ micEnabled: true }, r); });
  await new Promise((r) => setTimeout(r, 20));
  check("bar re-created after second toggle ON", barExists());

  console.log("\n" + pass + " passed, " + fail + " failed");
  process.exit(fail ? 1 : 0);
})();
