import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

// Run the real settings submit handler with an in-memory preference store.
const elements = new Map();
function element(name) {
  if (!elements.has(name)) {
    elements.set(name, {
      listeners: {},
      addEventListener(type, fn) { this.listeners[type] = fn; },
      querySelector(selector) { return element(name + " " + selector); },
      querySelectorAll() { return []; },
      replaceChildren() {}, setAttribute() {}, removeAttribute() {},
      showModal() { this.open = true; }, close() { this.open = false; },
    });
  }
  return elements.get(name);
}
const document = {...element("document"), getElementById: element};
const preferences = {win_key_launcher: true};
const writes = [];
const window = {...element("window"), themeHost: {
  active: "classic", availableThemes: () => [], core: {prefs: () => preferences},
  async saveSettings(value) { writes.push({...value}); Object.assign(preferences, value); },
}};
const source = readFileSync(new URL("../interface/app.js", import.meta.url), "utf8");
vm.runInNewContext(source, {window, document, setInterval() {}});
const open = () => element("settings-button").listeners.click();
const save = () => element("settings form").listeners.submit({
  submitter: {value: "save"}, preventDefault() {},
});
for (const enabled of [true, false]) {
  open();
  assert.equal(element("tray-reminders").checked, !enabled);
  assert.equal(element("win-key-launcher").checked, true);
  element("tray-reminders").checked = enabled;
  await save();
  assert.deepEqual(writes.at(-1), {tray_reminders: enabled});
}
assert.equal(writes.length, 2);
console.log("PASS settings persist standalone tray enable and disable");
