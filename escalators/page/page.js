const $ = (id) => document.getElementById(id),
  calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
const C = { ink: "#17130f", jade: "#0b6e5c", brass: "#f7c548", wall: "#ffd9c7", ray: "#ffcbb3", red: "#c2143a", white: "#fff", grey: "#b9aca3" };
let plan = "01001",
  run,
  spots,
  boards,
  t = 0,
  playing = false,
  last = 0;
const canvas = $("floor"),
  pen = canvas.getContext("2d");

$("switches").innerHTML = CHOICES.map(([name, text]) => `<button data-n="${name}"><span>${text}</span><span class="state"><i></i><em style="font-style:normal"></em></span></button>`).join("");
for (const [i, b] of [...$("switches").children].entries()) b.onclick = () => choose([...plan].map((x, j) => (j === i ? (x === "1" ? "0" : "1") : x)).join(""));

const percent = (key) => {
  const c = count(DATA[key]);
  return (100 * c.lost) / c.came;
};
const order = Object.keys(DATA).sort((a, b) => percent(a) - percent(b) || b.localeCompare(a));
const say = (key) => CHOICES.map(([, text], i) => (key[i] === "1" ? "" : "not ") + text.toLowerCase()).join(", ");
$("ways").innerHTML = order
  .map((key) => {
    const p = percent(key);
    return `<li><button data-k="${key}" aria-label="${say(key)}: ${Math.round(p)}% lost"><span class="dots">${[...key].map((x) => `<b class="${x === "1" ? "on" : ""}"></b>`).join("")}</span><span class="len"><span style="width:${p}%"></span></span><span class="num">${p && p < 1 ? "<1" : Math.round(p)}%</span></button></li>`;
  })
  .join("");
for (const b of $("ways").querySelectorAll("button"))
  b.onclick = () => {
    choose(b.dataset.k);
    $("switches").scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
  };

function choose(key) {
  plan = key;
  run = DATA[key];
  spots = places(run);
  boards = board(run, key);
  // The recorder looks a few times a second, so a copy can last a moment longer than it noticed.
  run.riders.forEach(([at, took], i) => {
    const pod = run.pods[boards[i]];
    if (pod?.gone && at < pod.gone) pod.gone = Math.max(pod.gone, at + took);
  });
  [...$("switches").children].forEach((b, i) => {
    const yes = key[i] === "1";
    b.setAttribute("aria-pressed", yes);
    b.querySelector("em").textContent = yes ? "Yes" : "No";
  });
  for (const b of $("ways").querySelectorAll("button")) b.setAttribute("aria-current", b.dataset.k === key);
  $("yaml").innerHTML = yaml(key)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/^(\s*#.*|.*(?:Recreate|app:broken).*)$/gm, '<span class="off">$1</span>');
  $("when").max = run.end;
  t = calm ? run.end : 0;
  playing = !calm;
  last = 0;
  score();
  paint();
}

function score() {
  const c = count(run),
    part = [];
  if (c.closed) part.push(`${c.closed} walked up to one that wasn’t running`);
  if (c.cut) part.push(`${c.cut} ${c.cut === 1 ? "was" : "were"} still riding when it stopped`);
  if (c.stuck) part.push(`${c.stuck} got on one that doesn’t work`);
  $("score").className = "score" + (c.lost ? "" : " fine");
  $("score").innerHTML = `<strong>${c.lost ? c.lost : "Nobody"}</strong><div><p>${c.lost ? `of ${c.came} shoppers never made it up.${part.length ? " " + part.join(", ").replace(/, ([^,]*)$/, " and $1") + "." : ""}` : `was lost. All ${c.came} shoppers made it up.`}</p><p class="why">${why()}</p></div>`;
}

/* The canvas. x and y are in units where the floor is 1200 wide, or 600 on a phone. */
let W = 1200,
  H = 560,
  scale = 1;
function size() {
  const css = canvas.parentElement.clientWidth,
    dpr = Math.min(2, devicePixelRatio || 1);
  W = css < 620 ? 620 : 1200;
  H = css < 620 ? 680 : 560;
  canvas.width = css * dpr;
  canvas.height = (css * dpr * H) / W;
  scale = (css * dpr) / W;
}
const SLOTS = Math.max(...Object.values(DATA).map((r) => Math.max(...places(r)) + 1));
function geometry() {
  const small = W < 700,
    rows = 1,
    left = small ? 14 : 40,
    wide = (W - left * 2) / SLOTS,
    top = small ? 150 : 128,
    foot = H - (small ? 170 : 128);
  return { small, left, wide, top, foot, run: wide * 0.42, rows };
}
const ends = (g, i) => {
  const x = g.left + g.wide * i + g.wide * 0.27;
  return { x0: x, y0: g.foot, x1: x + g.run, y1: g.top };
};
function person(x, y, colour, big = 1) {
  pen.beginPath();
  pen.arc(x, y - 17 * big, 5.4 * big, 0, 7);
  pen.roundRect(x - 5 * big, y - 11.5 * big, 10 * big, 12 * big, [5 * big, 5 * big, 1, 1]);
  pen.lineWidth = 3;
  pen.strokeStyle = C.white;
  pen.stroke();
  pen.fillStyle = colour;
  pen.fill();
}
const tint = (i) => ["#17130f", "#0b6e5c", "#7a3b12", "#2b4a9b", "#5b2a6e"][(i * 7) % 5];

function paint() {
  const g = geometry();
  pen.setTransform(scale, 0, 0, scale, 0, 0);
  pen.fillStyle = C.wall;
  pen.fillRect(0, 0, W, H);
  // A sunburst on the wall, the top floor and the ground floor.
  pen.fillStyle = C.ray;
  for (let i = 0; i < 18; i += 2) {
    pen.beginPath();
    pen.moveTo(W / 2, g.foot);
    pen.arc(W / 2, g.foot, W, Math.PI + (i * Math.PI) / 18, Math.PI + ((i + 1) * Math.PI) / 18);
    pen.fill();
  }
  pen.fillStyle = C.jade;
  pen.fillRect(0, g.top, W, 14);
  pen.fillStyle = C.brass;
  pen.fillRect(0, g.top + 14, W, 6);
  pen.fillStyle = C.white;
  pen.fillRect(0, g.foot, W, H - g.foot);
  pen.fillStyle = C.ink;
  pen.fillRect(0, g.foot, W, 4);
  pen.textAlign = "center";
  run.pods.forEach((pod, i) => escalator(g, pod, spots[i]));
  // Everyone on the move right now, and everyone who gave up so far.
  const given = [];
  run.riders.forEach(([at, took, result], i) => {
    const slot = boards[i] >= 0 ? spots[boards[i]] : -1,
      e = ends(g, Math.max(0, slot)),
      door = slot < 0 ? { x: W * 0.5 + ((i * 37) % 200) - 100, y: g.foot + 34 } : { x: e.x0, y: e.y0 };
    if (t < at - 700) return;
    if (t < at) {
      const k = (t - at + 700) / 700,
        x = ((i * 71) % 100) / 100;
      person(door.x + (x - 0.5) * 190 * (1 - k), H + 26 + (door.y - H - 26) * k, tint(i));
    } else if (t < at + took) {
      const k = result === "up" ? (t - at) / took : (t - at) / 1600;
      person(e.x0 + (e.x1 - e.x0) * k, e.y0 + (e.y1 - e.y0) * k, tint(i));
    } else if (result === "up") {
      const k = (t - at - took) / 700;
      if (k < 1) person(e.x1 + 16 * k, e.y1 - 1, tint(i));
    } else given.push([i, at + took, took, result, e, door]);
  });
  const each = g.small ? 34 : 64;
  given.sort((a, b) => a[1] - b[1]);
  given.forEach(([i, end, took, result, e, door], n) => {
    const x = 26 + (n % each) * ((W - 52) / (each - 1)),
      y = H - 8 - Math.floor(n / each) * 23,
      k = Math.min(1, (t - end) / 650),
      from = result === "cut" ? { x: e.x0 + ((e.x1 - e.x0) * took) / 1600, y: e.y0 + ((e.y1 - e.y0) * took) / 1600 } : door;
    person(from.x + (x - from.x) * k, from.y + (y - from.y) * k * k, C.red);
  });
  const c = count(run, t);
  $("when").value = t;
  $("clock").textContent = `${Math.max(0, t / 1000).toFixed(0)} s`;
  $("play").textContent = playing ? "Pause" : t >= run.end ? "Again" : "Play";
  pen.textAlign = "left";
  pen.font = `400 ${g.small ? 34 : 36}px Show`;
  pen.fillStyle = C.ink;
  const text = `${c.up} up`,
    y = g.small ? 48 : 52;
  pen.fillText(text, 20, y);
  const w = pen.measureText(text).width;
  if (c.lost) {
    pen.fillStyle = C.red;
    pen.fillText(`${c.lost} lost`, 20 + w + 26, y);
  }
  pen.textAlign = "right";
  pen.font = `500 ${g.small ? 21 : 19}px Text`;
  pen.fillStyle = C.ink;
  pen.fillText(t < run.swap ? "Before the swap" : run.pods.some((p) => p.version === "old" && phase(p, plan, t)) ? "Swapping" : run.pods.some((p) => ["open", "early"].includes(phase(p, plan, t))) ? "All new" : "Nothing’s running", W - 20, y - 6);
  canvas.setAttribute("aria-label", `${c.up} shoppers up and ${c.lost} lost after ${(t / 1000).toFixed(0)} seconds`);
}

const SIGN = { starting: "Not yet", waiting: "Not yet", early: "Open", open: "Open", leaving: "Closing", stopping: "Closed" };
function escalator(g, pod, slot) {
  const now = phase(pod, plan, t);
  if (!now) return;
  const e = ends(g, slot),
    broken = pod.version === "new" && plan[4] === "0",
    runs = now === "open" || now === "leaving" || (now === "stopping" && on(plan, "finish")) || now === "waiting",
    half = Math.min(17, g.wide * 0.14),
    colour = pod.version === "old" ? C.brass : C.jade;
  pen.lineJoin = "round";
  pen.beginPath();
  pen.moveTo(e.x0 - half, e.y0);
  pen.lineTo(e.x1 - half, e.y1);
  pen.lineTo(e.x1 + half, e.y1);
  pen.lineTo(e.x0 + half, e.y0);
  pen.closePath();
  pen.fillStyle = colour;
  pen.fill();
  pen.lineWidth = 3.5;
  pen.strokeStyle = C.ink;
  pen.stroke();
  // Steps move only while it's really running.
  const move = runs && !broken ? (t / 1600) * 12 : 0;
  pen.lineWidth = 2;
  for (let i = 0; i < 12; i++) {
    const k = (((i + move) % 12) + 0.5) / 12,
      x = e.x0 + (e.x1 - e.x0) * k,
      y = e.y0 + (e.y1 - e.y0) * k;
    pen.beginPath();
    pen.moveTo(x - half + 3, y);
    pen.lineTo(x + half - 3, y);
    pen.stroke();
  }
  // The sign says what Kubernetes believes. The tape says what's true.
  const dead = !runs || broken;
  if (dead) {
    const x = (e.x0 + e.x1) / 2,
      y = (e.y0 + e.y1) / 2;
    pen.save();
    pen.translate(x, y);
    pen.rotate(-0.28);
    pen.fillStyle = C.white;
    const tag = g.small ? 33 : half * 2.2;
    pen.fillRect(-tag, -14, tag * 2, 28);
    pen.lineWidth = 3;
    pen.strokeRect(-tag, -14, tag * 2, 28);
    pen.fillStyle = C.red;
    pen.font = `600 ${g.small ? 14 : 16}px Text`;
    pen.fillText(broken && now !== "starting" ? "Broken" : now === "stopping" ? "Stopped" : "Starting", 0, 5.5);
    pen.restore();
  }
  const w = g.wide * (g.small ? 0.94 : 0.62),
    y = g.top - 62,
    open = now === "open" || now === "early";
  pen.fillStyle = open ? C.ink : C.white;
  pen.beginPath();
  pen.roundRect(e.x1 - w / 2, y, w, 30, [14, 14, 0, 0]);
  pen.fill();
  pen.lineWidth = 3;
  pen.stroke();
  pen.fillStyle = open ? C.brass : C.ink;
  pen.font = `500 ${g.small ? 16 : 17}px Text`;
  pen.fillText(SIGN[now], e.x1, y + 21);
}

$("play").onclick = () => {
  if (t >= run.end) t = 0;
  playing = !playing;
  last = 0;
  paint();
};
$("when").oninput = () => {
  playing = false;
  t = +$("when").value;
  paint();
};
function frame(now) {
  if (playing) {
    if (last) t = Math.min(run.end, t + (now - last) * 1.5);
    last = now;
    if (t >= run.end) playing = false;
    paint();
  }
  requestAnimationFrame(frame);
}
addEventListener("resize", () => (size(), paint()));

const safe = order.filter((k) => !count(DATA[k]).lost);
$("lesson").textContent = `${safe.length} of them lost nobody. All ${safe.length} swap one at a time and wait until each new one is running. Without both of those, no plan was safe. The five marks are your five choices, in order.`;
const TERMS = [
  ["Open a new one only once it’s running", "A readiness probe. The app says when it’s ready, and gets no visitors before that."],
  ["Swap them one at a time", "A rolling update. The other choice, Recreate, stops every old copy first."],
  ["Let people reach the top before stopping one", "Graceful shutdown. When it’s told to stop, the app finishes what it’s doing first."],
  ["Send people elsewhere for 3 seconds before stopping one", "A preStop pause. It takes a moment for everyone to hear that a copy is closing."],
];
$("terms").innerHTML = TERMS.map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join("");
$("notes").innerHTML = [
  "Each plan was run once, for 32 seconds with 8 shoppers a second. Run them again and the numbers move by a few.",
  "It was a small one-machine cluster. On a big one, news that a copy is closing takes longer to spread, so the pause matters more.",
  "Stopping all four at once cuts people off even with the 3-second pause. With nowhere else to send them, Kubernetes keeps using the ones that are closing.",
  "Shoppers don’t try again here. Real apps often retry, which hides some of this.",
  "Someone who gets cut off never learns which escalator they were on, so the picture puts them on the one that stopped at that moment.",
  "Letting people finish is something the app has to do itself, so it isn’t in the settings above.",
].map((x) => `<li>${x}</li>`).join("");

function why() {
  const is = (n) => on(plan, n);
  if (!is("works") && is("check") && is("turns")) return "The first new one never got going, so the swap stopped there. The four old ones stayed open.";
  if (!is("works") && is("check")) return "The old ones were already gone when it turned out the new ones don’t work.";
  if (!is("works")) return "Nobody checked the new ones before opening them, so the old ones were all taken away.";
  if (!is("turns")) return "With all four down at once, there’s nothing to ride until the new ones start up.";
  if (!is("check")) return "A new one takes 3 seconds to get going, but people were sent to it right away.";
  if (is("pause")) return "Every new one was running before an old one closed, and nobody was sent to one that was about to stop.";
  return is("finish") ? "They were already on their way to an escalator as it closed." : "Each old one stopped with people still on it.";
}
size();
choose(plan);
document.fonts.ready.then(paint);
requestAnimationFrame(frame);
