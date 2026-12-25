// What was recorded, and how to read it. A plan is five yes/no choices, written as five digits: 11111 is all of them.

export const CHOICES = [
  ["check", "Open a new one only once it’s running"],
  ["turns", "Swap them one at a time"],
  ["finish", "Let people reach the top before stopping one"],
  ["pause", "Send people elsewhere for 3 seconds before stopping one"],
  ["works", "The new escalators work"],
];
export const WARM_UP = 3000;
export const on = (plan, name) => plan[CHOICES.findIndex(([n]) => n === name)] === "1";

/** How many people came, how many got to the top, and what happened to the rest. */
export function count(run, until = Infinity) {
  const out = { came: 0, up: 0, closed: 0, cut: 0, stuck: 0 };
  for (const [at, took, result] of run.riders) {
    if (at <= until) out.came++;
    if (at + took <= until) out[result]++;
  }
  out.lost = out.closed + out.cut + out.stuck;
  return out;
}

/** When a copy really ran, whatever Kubernetes believed: from the end of its warm-up until it was told to stop. */
export function life(pod, plan, end) {
  const runs = pod.started === undefined ? Infinity : pod.version === "old" && pod.seen < 0 ? pod.seen : pod.started + WARM_UP,
    told = pod.closing === undefined ? Infinity : pod.closing + (on(plan, "pause") ? 3000 : 0);
  return { runs, told, gone: pod.gone ?? end + 1e6 };
}

export function phase(pod, plan, t) {
  const { runs, told, gone } = life(pod, plan, Infinity);
  if (t < pod.seen || t >= gone) return null;
  if (pod.closing !== undefined && t >= pod.closing) return t < told ? "leaving" : "stopping";
  if (t < runs) return pod.open !== undefined && t >= pod.open ? "early" : "starting";
  return pod.open !== undefined && t >= pod.open ? "open" : "waiting";
}

/** Give every copy a place on the floor. A new one can take a place once the last one there is gone. */
export function places(run) {
  const free = [];
  return run.pods.map((pod) => {
    let at = free.findIndex((until) => until <= pod.seen);
    if (at < 0) at = free.length;
    free[at] = pod.gone ?? Infinity;
    return at;
  });
}

/** Someone who was cut off never found out which copy they were on, so pick the one that stopped at that moment. */
export function board(run, plan) {
  return run.riders.map(([at, took, result, pod]) => {
    if (pod >= 0) return pod;
    const end = at + took,
      near = (test, when) => {
        let best = -1,
          gap = Infinity;
        run.pods.forEach((p, i) => {
          const d = Math.abs(when(p) - end);
          if (test(p) && d < gap) ((gap = d), (best = i));
        });
        return best;
      };
    if (result === "cut") return near((p) => p.closing !== undefined && p.seen <= at, (p) => life(p, plan, 0).told);
    // Turned away: it was a copy that wasn’t running yet, or one that had already stopped.
    return run.pods.findIndex((p) => ["early", "stopping"].includes(phase(p, plan, at)));
  });
}

export function yaml(plan) {
  const line = (yes, text, else_) => (yes ? [text] : else_ ? [else_] : []);
  return [
    "spec:",
    "  replicas: 4",
    "  strategy:",
    ...(on(plan, "turns") ? ["    type: RollingUpdate", "    rollingUpdate:", "      maxSurge: 1", "      maxUnavailable: 0"] : ["    type: Recreate"]),
    "  template:",
    "    spec:",
    "      containers:",
    "        - name: app",
    `          image: ${on(plan, "works") ? "app:new" : "app:broken"}`,
    ...line(on(plan, "check"), "          readinessProbe:\n            httpGet: { path: /ready, port: 8080 }\n            periodSeconds: 1", "          # no readinessProbe"),
    ...line(on(plan, "pause"), "          lifecycle:\n            preStop:\n              sleep: { seconds: 3 }", "          # no preStop pause"),
  ].join("\n");
}
