const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

function host() {
  const nodes = new Map();
  function node() {
    return {
      textContent: "",
      children: [],
      attributes: {},
      listeners: new Map(),
      hidden: false,
      classList: { toggle() {} },
      append(...items) {
        this.children.push(...items);
      },
      replaceChildren(...items) {
        this.children = items;
        this.textContent = "";
      },
      setAttribute(key, value) {
        this.attributes[key] = value;
      },
      removeAttribute(key) {
        delete this.attributes[key];
      },
      addEventListener(name, handler) {
        this.listeners.set(name, handler);
      },
      showModal() {
        this.open = true;
      },
      close() {
        this.open = false;
      },
    };
  }
  const document = {
    querySelector(selector) {
      if (!nodes.has(selector)) nodes.set(selector, node());
      return nodes.get(selector);
    },
    querySelectorAll() {
      return [];
    },
    createElement: node,
    createElementNS: node,
    createTextNode(text) {
      return { textContent: text };
    },
    getElementById(id) {
      return this.querySelector("#" + id);
    },
  };
  const pending = [];
  const context = {
    document,
    console,
    setInterval() {},
    fetch(url) {
      const request = deferred();
      pending.push({ url, ...request });
      return request.promise;
    },
  };
  let source = fs.readFileSync(
    path.join(__dirname, "../delivery/static/app.js"),
    "utf8",
  );
  source = source.replace("await refresh(true);", "");
  source += `\n globalThis.probe = {
    loadDetail, select, refresh, element, renderObservation,
    set(value) { if ('state' in value) state=value.state; if ('selected' in value) selected=value.selected; if ('detail' in value) detail=value.detail; if ('cursor' in value) cursor=value.cursor; },
    get() { return {state,selected,detail,cursor}; },
    skipDraw() { renderDetail=()=>{}; renderHistory=()=>{}; renderQualification=()=>{}; },
    skipObservationDraw() { renderObservation=()=>{}; }
  };`;
  vm.runInNewContext(source, context, {
    filename: "actual-app-host-double.js",
  });
  return { probe: context.probe, pending, nodes, document };
}

function respond(request, value, ok = true) {
  request.resolve({ ok, status: ok ? 200 : 503, json: async () => value });
}

test("older detail response cannot replace a newer operation selection", async () => {
  const h = host();
  h.probe.skipDraw();
  h.probe.set({ state: { operations: [], labels: {} }, selected: "old" });
  const old = h.probe.loadDetail("old", true);
  h.probe.set({ selected: "new" });
  const current = h.probe.loadDetail("new", true);
  respond(h.pending[1], {
    operation: { id: "new" },
    observations: [{ id: 1 }],
  });
  await current;
  respond(h.pending[0], {
    operation: { id: "old" },
    observations: [{ id: 2 }],
  });
  await old;
  assert.equal(h.probe.get().detail.operation.id, "new");
});

test("newer state response wins over an older refresh", async () => {
  const h = host();
  h.probe.skipDraw();
  const old = h.probe.refresh();
  const current = h.probe.refresh();
  respond(h.pending[1], {
    live: false,
    operations: [],
    labels: {},
    marker: "new",
  });
  await current;
  respond(h.pending[0], {
    live: true,
    operations: [],
    labels: {},
    marker: "old",
  });
  await old;
  assert.equal(h.probe.get().state.marker, "new");
});

test("changing the cursor fences a pending source inspector response", async () => {
  const h = host();
  h.probe.skipObservationDraw();
  h.probe.set({
    selected: "selected",
    cursor: 0,
    detail: { observations: [{ sequence: 4 }, { sequence: 5 }] },
  });
  const opening = h.document
    .querySelector("#inspect-json")
    .listeners.get("click")();
  h.document.querySelector("#cursor").listeners.get("input")({
    target: { value: "1" },
  });
  respond(h.pending[0], {
    sequence: 4,
    observed_at: "fixture",
    hash: "fixture",
    payload: {},
  });
  await opening;
  assert.notEqual(h.document.querySelector("#source-dialog").open, true);
});

test("select clears a prior export before its network response arrives", async () => {
  const h = host();
  h.probe.skipDraw();
  h.probe.set({ state: { operations: [], labels: {} }, selected: "old" });
  const link = h.document.querySelector("#export");
  link.setAttribute("href", "/old");
  const selecting = h.probe.select("new");
  assert.equal(link.attributes.href, undefined);
  assert.equal(link.attributes["aria-disabled"], "true");
  respond(h.pending[0], { operation: { id: "new" }, observations: [] });
  await selecting;
});

test("pending operation clears old observation fields", () => {
  const h = host();
  h.probe.set({ detail: { observations: [] }, cursor: 0 });
  h.document.querySelector("#received-at").textContent = "old timestamp";
  h.document
    .querySelector("#traffic-response")
    .append({ textContent: "old response" });
  h.probe.renderObservation();
  assert.equal(h.document.querySelector("#received-at").textContent, "—");
  assert.equal(
    h.document.querySelector("#traffic-response").children.length,
    0,
  );
});

test("untrusted text is assigned as text rather than parsed markup", () => {
  const h = host();
  const attack = '<img src=x onerror="globalThis.pwned=true">';
  const result = h.probe.element("span", attack);
  assert.equal(result.textContent, attack);
  assert.equal(result.innerHTML, undefined);
});
