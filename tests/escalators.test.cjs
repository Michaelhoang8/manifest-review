const assert = require("node:assert/strict");
const test = require("node:test");
const runs = require("../escalators/recorded.json");

const load = import("../escalators/model.js");

test("every plan was recorded with the same crowd, and everyone is accounted for", async () => {
  const { count } = await load;
  assert.equal(Object.keys(runs).length, 32);
  for (const run of Object.values(runs)) {
    const c = count(run);
    assert.equal(c.came, 256);
    assert.equal(c.up + c.lost, c.came);
  }
});

test("the safe plans are the ones the page says", async () => {
  const { count, on } = await load;
  const safe = Object.keys(runs).filter((k) => !count(runs[k]).lost);
  assert.equal(safe.length, 6);
  for (const k of safe) assert.ok(on(k, "check") && on(k, "turns"));
});

test("people who got to the top were on a copy that was really running", async () => {
  const { life } = await load;
  for (const [plan, run] of Object.entries(runs))
    for (const [at, took, result, pod] of run.riders) {
      if (result !== "up") continue;
      const { runs: from } = life(run.pods[pod], plan, run.end);
      // The recorder looks a few times a second, so allow it to be half a second off.
      assert.ok(at + 500 >= from, `${plan} at ${at}, running from ${from}`);
    }
});

test("no two copies share a place at the same time", async () => {
  const { places } = await load;
  for (const run of Object.values(runs)) {
    const spot = places(run);
    run.pods.forEach((a, i) => run.pods.forEach((b, j) => {
      if (i < j && spot[i] === spot[j]) assert.ok((a.gone ?? Infinity) <= b.seen || (b.gone ?? Infinity) <= a.seen);
    }));
  }
});

test("the settings follow the plan", async () => {
  const { yaml } = await load;
  assert.match(yaml("11111"), /maxUnavailable: 0[^]*readinessProbe:[^]*preStop:/);
  assert.match(yaml("00000"), /type: Recreate[^]*app:broken[^]*# no readinessProbe[^]*# no preStop/);
});
