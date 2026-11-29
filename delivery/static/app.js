const $ = (selector) => document.querySelector(selector);
const NS = "http://www.w3.org/2000/svg";
let state = null;
let selected = null;
let detail = null;
let cursor = 0;
let followLatest = true;
let requestRevision = 0;
let stateRevision = 0;
let sourceRevision = 0;
let activeView = "rollout";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function svg(tag, attributes, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attributes))
    node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, value) {
  const response = await fetch(
    path,
    value
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Portfolio-Client": "browser",
          },
          body: JSON.stringify(value),
        }
      : undefined,
  );
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}

function notice(message = "") {
  $("#notice").textContent = message;
  $("#notice").hidden = !message;
}

function name(operation) {
  const labels = {
    baseline: "Baseline",
    "readiness-failure": "Readiness failure",
    recovery: "Recovery",
    rollback: "Rollback",
    "lost-ack-recovery": "Lost acknowledgement",
  };
  return (
    labels[state.labels[operation.id]] ||
    `Deploy ${operation.definition.release}`
  );
}

function time(value) {
  return new Date(value).toLocaleTimeString("en-GB", {
    hour12: false,
    timeZone: "UTC",
  });
}

function renderHistory() {
  const list = $("#operation-list");
  list.replaceChildren();
  for (const operation of state.operations) {
    const button = element("button", undefined, "operation");
    button.setAttribute("aria-current", String(operation.id === selected));
    const title = element("span", name(operation), "operation-name");
    const metadata = element("span", undefined, "operation-meta");
    const status = element("span");
    status.append(
      element("i", undefined, `state-dot ${operation.status}`),
      document.createTextNode(operation.status),
    );
    metadata.append(status, element("span", time(operation.created_at)));
    button.append(title, metadata);
    button.addEventListener("click", () => select(operation.id));
    list.append(button);
  }
}

async function refresh(initial = false) {
  const revision = ++stateRevision;
  try {
    const loaded = await api("/api/delivery/state");
    if (revision !== stateRevision) return;
    state = loaded;
    $("#mode").textContent = loaded.live
      ? "Live local cluster"
      : "Recorded local study";
    $("#new-operation").disabled =
      !loaded.live ||
      loaded.operations.some((x) =>
        ["pending", "applying", "observing"].includes(x.status),
      );
    if (!selected && loaded.operations.length) {
      const failure = loaded.operations.find(
        (x) => loaded.labels[x.id] === "readiness-failure",
      );
      await select((failure || loaded.operations[0]).id);
    } else {
      renderHistory();
      if (selected) await loadDetail(selected, false);
    }
    renderQualification();
  } catch (error) {
    if (revision === stateRevision) notice(error.message);
  }
}

function setView(view) {
  activeView = view;
  $("#rollout-view").hidden = view !== "rollout";
  $("#qualification-view").hidden = view !== "qualification";
  $("#rollout-tab").setAttribute(
    "aria-current",
    view === "rollout" ? "page" : "false",
  );
  $("#qualification-tab").setAttribute(
    "aria-current",
    view === "qualification" ? "page" : "false",
  );
  if (view === "rollout" && detail?.observations.length) renderTimeline();
}

async function select(identifier) {
  selected = identifier;
  detail = null;
  followLatest = true;
  sourceRevision += 1;
  notice();
  $("#export").removeAttribute("href");
  $("#export").setAttribute("aria-disabled", "true");
  setView("rollout");
  renderHistory();
  try {
    await loadDetail(identifier, true);
  } catch (error) {
    if (selected === identifier) notice(error.message);
  }
}

async function loadDetail(identifier, reset) {
  const revision = ++requestRevision;
  const loaded = await api(`/api/delivery/operations/${identifier}`);
  if (revision !== requestRevision || selected !== identifier) return;
  detail = loaded;
  if (reset || followLatest)
    cursor = Math.max(0, loaded.observations.length - 1);
  else cursor = Math.min(cursor, Math.max(0, loaded.observations.length - 1));
  renderDetail();
}

function renderDetail() {
  const operation = detail.operation;
  const active = ["pending", "applying", "observing"].includes(
    operation.status,
  );
  $("#observer-controls").hidden = !state.live || !active;
  $("#operation-label").textContent = name(operation);
  $("#release-title").textContent = operation.definition.release;
  $("#operation-status").replaceChildren(
    element("span", operation.status, `state-label ${operation.status}`),
    element("span", `${time(operation.created_at)} UTC`),
  );
  $("#export").href = `/api/delivery/operations/${operation.id}/export`;
  $("#export").setAttribute("aria-disabled", "false");
  $("#export").setAttribute("download", "");
  const events = $("#event-history");
  events.replaceChildren();
  for (const event of detail.events.filter((x) => x.kind !== "observation")) {
    const row = element("li");
    row.append(
      element("strong", `${event.sequence} · ${event.kind}`),
      document.createTextNode(
        event.payload?.detail ||
          event.payload?.meaning ||
          time(event.observed_at),
      ),
    );
    events.append(row);
  }
  renderObservation();
}

function showPod(pod) {
  const dl = $("#pod-details");
  dl.replaceChildren();
  for (const [label, value] of [
    ["Name", pod.name],
    ["UID", pod.uid],
    ["ReplicaSet UID", pod.owner_uid],
    [
      "Phase / readiness",
      `${pod.phase} / ${pod.ready ? "Ready" : "Not ready"}`,
    ],
    ["Restarts", String(pod.restarts)],
    ["Runtime image ID", pod.image_ids.join("\n") || "Not yet reported"],
  ]) {
    dl.append(element("dt", label), element("dd", value));
  }
  $("#pod-dialog").showModal();
}

function renderObservation() {
  const observation = detail.observations[cursor];
  $("#cursor").max = String(Math.max(0, detail.observations.length - 1));
  $("#cursor").value = String(cursor);
  $("#cursor").disabled = !detail.observations.length;
  $("#inspect-json").disabled = !observation;
  $("#lanes").replaceChildren();
  if (!observation) {
    for (const selector of [
      "#generation",
      "#cursor-label",
      "#controller-condition",
      "#traffic-response",
      "#conditions",
      "#timeline",
    ])
      $(selector).replaceChildren();
    for (const selector of ["#received-at", "#event-id", "#image-hash"])
      $(selector).textContent = "—";
    $("#lanes").append(
      element("p", "Waiting for the first API observation.", "lane-empty"),
    );
    return;
  }
  $("#generation").textContent =
    `Generation ${observation.generation} · observed ${observation.observed_generation}`;
  $("#cursor-label").textContent =
    `Attempt ${observation.observer_attempt} · ${cursor + 1} / ${detail.observations.length} · ${(observation.elapsed_ms / 1000).toFixed(1)} s`;
  const progressing = observation.conditions.find(
    (condition) => condition.type === "Progressing",
  );
  $("#controller-condition").textContent =
    progressing?.reason || "Waiting for controller";
  $("#controller-condition").classList.toggle(
    "failed",
    progressing?.status === "False",
  );
  for (const release of ["v1", "v2-unready", "v2"]) {
    const group = observation.replica_sets.find((rs) => rs.release === release);
    const lane = element(
      "section",
      undefined,
      `lane ${release} ${group ? "" : "empty"}`,
    );
    const title = element("div", undefined, "lane-title");
    title.append(
      element("h3", release, "release-marker"),
      element(
        "span",
        group ? `Revision ${group.revision}` : "Not created",
        "lane-count",
      ),
    );
    lane.append(
      title,
      element(
        "span",
        group?.name || "No ReplicaSet in this observation",
        "rs-name",
      ),
    );
    const pods = observation.pods.filter(
      (pod) => group && pod.owner_uid === group.uid,
    );
    const podGroup = element("div", undefined, "pod-group");
    for (const pod of pods) {
      const button = element(
        "button",
        undefined,
        `pod ${pod.ready ? "ready" : "unready"} ${pod.terminating ? "terminating" : ""}`,
      );
      button.setAttribute(
        "aria-label",
        `${pod.name}, ${pod.ready ? "ready" : "not ready"}, inspect identity`,
      );
      button.append(
        element("span", undefined, "pod-symbol"),
        element("span", pod.name.split("-").at(-1), "pod-name"),
        element(
          "span",
          pod.terminating ? "Terminating" : pod.ready ? "Ready" : "Not ready",
          "pod-state",
        ),
      );
      button.addEventListener("click", () => showPod(pod));
      podGroup.append(button);
    }
    if (!pods.length)
      podGroup.append(
        element("p", group ? "Scaled to zero" : "—", "lane-empty"),
      );
    lane.append(podGroup);
    $("#lanes").append(lane);
  }
  const traffic = observation.traffic;
  $("#traffic-response").replaceChildren(
    element(
      "span",
      traffic.ok
        ? `${traffic.body.release} · ${traffic.elapsed_ms.toFixed(1)} ms`
        : "Sample failed",
      traffic.ok ? "ok" : "error",
    ),
    element("small", traffic.ok ? traffic.body.pod : traffic.error),
  );
  $("#received-at").textContent = observation.observed_at;
  $("#event-id").textContent =
    `${observation.sequence} · ${observation.hash.slice(0, 12)}`;
  $("#image-hash").textContent =
    detail.operation.definition.image.manifest_digest;
  const conditions = $("#conditions");
  conditions.replaceChildren();
  for (const condition of observation.conditions) {
    const row = element("div", undefined, "condition");
    row.append(
      element("span", condition.type),
      element("span", condition.status),
      element("span", condition.reason),
    );
    conditions.append(row);
  }
  renderTimeline();
}

function renderTimeline() {
  const chart = $("#timeline");
  chart.replaceChildren();
  const selectedObservation = detail.observations[cursor];
  const points = detail.observations.filter(
    (point) => point.observer_attempt === selectedObservation.observer_attempt,
  );
  const max = Math.max(1, points.at(-1)?.elapsed_ms || 1);
  const width = Math.max(280, chart.clientWidth || 960);
  const right = width - 10;
  const span = right - 32;
  chart.setAttribute("viewBox", `0 0 ${width} 164`);
  const x = (point) => 32 + (point.elapsed_ms / max) * span;
  const y = (value) => 102 - value * 27;
  for (let value = 0; value <= 3; value++) {
    chart.append(
      svg("line", {
        x1: 32,
        x2: right,
        y1: y(value),
        y2: y(value),
        class: "grid",
      }),
      svg("text", { x: 9, y: y(value) + 4 }, String(value)),
    );
  }
  for (const field of ["available", "updated"]) {
    chart.append(
      svg("polyline", {
        points: points
          .map((point) => `${x(point)},${y(point[field])}`)
          .join(" "),
        class: field,
      }),
    );
  }
  for (const point of points)
    chart.append(
      svg("circle", {
        cx: x(point),
        cy: 125,
        r: 2.4,
        class: `sample ${point.traffic.ok ? "" : "failed"}`,
      }),
    );
  for (let tick = 0; tick <= 4; tick++)
    chart.append(
      svg(
        "text",
        {
          x: 32 + (tick / 4) * span,
          y: 153,
          "text-anchor": tick === 4 ? "end" : tick === 0 ? "start" : "middle",
        },
        `${(((max / 1000) * tick) / 4).toFixed(1)} s`,
      ),
    );
  if (selectedObservation)
    chart.append(
      svg("line", {
        x1: x(selectedObservation),
        x2: x(selectedObservation),
        y1: 13,
        y2: 135,
        class: "cursor",
      }),
    );
  chart.setAttribute(
    "aria-label",
    `${points.length} sequential observations over ${(max / 1000).toFixed(1)} seconds; available and updated replica counts, plus individual HTTP samples.`,
  );
}

function renderQualification() {
  const table = $("#qualification-table");
  table.replaceChildren();
  for (const operation of [...state.operations].reverse()) {
    if (!state.labels[operation.id]) continue;
    const row = element("div", undefined, "qualification-row");
    const button = element("button", name(operation));
    button.addEventListener("click", () => select(operation.id));
    const status = element(
      "div",
      operation.status,
      `state-label ${operation.status}`,
    );
    status.append(element("small", operation.definition.release));
    const generation = element(
      "div",
      `Generation ${operation.applied?.generation || "—"}`,
    );
    generation.append(element("small", "API identity retained"));
    const attempts = element(
      "div",
      `${operation.attempts} observer attempt${operation.attempts === 1 ? "" : "s"}`,
    );
    attempts.append(element("small", time(operation.updated_at) + " UTC"));
    row.append(button, status, generation, attempts);
    table.append(row);
  }
}

$("#refresh").addEventListener("click", () => refresh());
$("#rollout-tab").addEventListener("click", () => setView("rollout"));
$("#qualification-tab").addEventListener("click", () =>
  setView("qualification"),
);
$("#cursor").addEventListener("input", (event) => {
  followLatest = false;
  cursor = Number(event.target.value);
  sourceRevision++;
  renderObservation();
});
$("#latest").addEventListener("click", () => {
  if (!detail) return;
  followLatest = true;
  cursor = Math.max(0, detail.observations.length - 1);
  sourceRevision++;
  renderObservation();
});
$("#new-operation").addEventListener("click", () => {
  $("#deploy-status").textContent = "";
  $("#deploy-dialog").showModal();
});
for (const [selector, action] of [
  ["#resume-observer", "resume"],
  ["#stop-observer", "cancel"],
]) {
  $(selector).addEventListener("click", async () => {
    if (!detail) return;
    const identifier = selected;
    const revision = detail.operation.revision;
    $(selector).disabled = true;
    try {
      await api(`/api/delivery/operations/${identifier}/${action}`, {
        revision,
      });
      if (selected === identifier) await refresh();
    } catch (error) {
      if (selected === identifier) notice(error.message);
    } finally {
      $(selector).disabled = false;
    }
  });
}
for (const button of document.querySelectorAll("[data-close]"))
  button.addEventListener("click", () =>
    document.getElementById(button.dataset.close).close(),
  );
$("#deploy-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.currentTarget.querySelector('[type="submit"]');
  submit.disabled = true;
  try {
    const result = await api("/api/delivery/operations", {
      release: new FormData(event.currentTarget).get("release"),
      request_key: crypto.randomUUID(),
    });
    $("#deploy-dialog").close();
    state = await api("/api/delivery/state");
    await select(result.operation.id);
  } catch (error) {
    $("#deploy-status").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
$("#inspect-json").addEventListener("click", async () => {
  const revision = ++sourceRevision;
  const identifier = selected;
  const sequence = detail.observations[cursor].sequence;
  try {
    const value = await api(
      `/api/delivery/operations/${identifier}/events/${sequence}`,
    );
    if (revision !== sourceRevision || identifier !== selected) return;
    $("#source-summary").textContent =
      `Event ${sequence} · received ${value.observed_at} · SHA-256 ${value.hash}`;
    $("#source-json").textContent = JSON.stringify(value, null, 2);
    $("#source-dialog").showModal();
  } catch (error) {
    notice(error.message);
  }
});
await refresh(true);
globalThis.addEventListener?.("resize", () => {
  if (detail?.observations.length && activeView === "rollout") renderTimeline();
});
setInterval(() => {
  if (
    state?.live &&
    state.operations.some((operation) =>
      ["pending", "applying", "observing"].includes(operation.status),
    )
  )
    refresh();
}, 1200);
