// Runs the inline script of voice/web/index.html against a stub DOM and a stub fetch, clicks
// "Start call" and prints the resulting state as JSON. No browser, no LiveKit: it checks the
// page's logic only. Usage: node web_page_harness.js <index.html> <token status> <token body JSON>
const fs = require("fs");
const vm = require("vm");

const [, , pagePath, statusArg, bodyArg, then] = process.argv;
const html = fs.readFileSync(pagePath, "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
const source = scripts[scripts.length - 1][1];

function element() {
  const el = {
    textContent: "",
    disabled: false,
    hidden: false,
    className: "",
    listeners: {},
    addEventListener(name, fn) { this.listeners[name] = fn; },
    appendChild() {},
    remove() {},
    replaceChildren() {},
    classList: { add() {} },
  };
  // Elements start hidden iff the markup says so; mirror `hidden` from the HTML below.
  return el;
}

const elements = {};
const document = {
  getElementById(id) {
    if (!elements[id]) {
      elements[id] = element();
      const tag = new RegExp(`<[^>]*id="${id}"[^>]*>`).exec(html);
      elements[id].hidden = !!tag && /\bhidden\b/.test(tag[0]);
    }
    return elements[id];
  },
  createElement: element,
  body: { appendChild() {} },
};

let fetches = 0;
const fetch = async () => {
  fetches += 1;
  return {
    ok: Number(statusArg) >= 200 && Number(statusArg) < 300,
    status: Number(statusArg),
    json: async () => JSON.parse(bodyArg),
  };
};

// The stub Room connects at once; `then` (5th argument) says what happens next: "voice_unavailable"
// (the agent's message, then the room closes), "ended" (it just closes), "no_answer" (time passes).
const handlers = {};
class Room {
  constructor() { this.localParticipant = { setMicrophoneEnabled: async () => {} }; }
  on(event, fn) { handlers[event] = fn; }
  async connect() {}
  async startAudio() {}
  async disconnect() { handlers.Disconnected(); }
}
const RoomEvent = {};
for (const name of ["TrackSubscribed", "TranscriptionReceived", "ActiveSpeakersChanged",
  "Disconnected", "DataReceived"]) RoomEvent[name] = name;
const LivekitClient = { Room, RoomEvent, Track: { Kind: { Audio: "audio" } } };

const timeouts = [];
const setTimeout = (fn) => timeouts.push(fn);
const clearTimeout = (id) => { if (id) timeouts[id - 1] = null; };

const context = {
  document, fetch, LivekitClient, console, setTimeout, clearTimeout, TextDecoder, Uint8Array,
  setInterval: () => 1, clearInterval() {},
};
context.window = context;
vm.createContext(context);
vm.runInContext(source, context);

(async () => {
  const button = document.getElementById("toggle");
  await button.listeners.click();
  const fetchedAfterFirstClick = fetches;
  if (then === "voice_unavailable") {
    handlers.DataReceived(new TextEncoder().encode(then), {}, 0, "receptio");
  }
  if (then === "voice_unavailable" || then === "ended") handlers.Disconnected();
  if (then === "no_answer") await timeouts.find(Boolean)();
  // A browser does not fire click on a disabled button, so neither does the harness.
  if (!then && !button.disabled) await button.listeners.click();
  const out = {
    buttonDisabled: button.disabled,
    buttonText: button.textContent,
    noticeText: document.getElementById("notice").textContent,
    noticeHidden: document.getElementById("notice").hidden,
    statusText: document.getElementById("status").textContent,
    clickAfterwardsFetched: fetches,
    fetchedAfterFirstClick,
  };
  process.stdout.write(JSON.stringify(out));
})();
