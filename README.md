# Manifest Review

What happens to the people using an app while it's being updated? It depends on a few settings most people never touch.

**[Keep the store open](escalators/)** shows it with escalators. Four of them are being swapped while shoppers keep coming. Pick a plan and watch who makes it up.

![Four escalators being swapped, with shoppers who didn't make it piling up in red](docs/images/escalators.webp)

Download [`escalators/index.html`](escalators/index.html) and open it. There's nothing to install.

Behind the picture is a real test. The escalators are copies of a small program, and all 32 plans were run on a real Kubernetes cluster with 256 visitors each.

| Plan | Visitors lost |
| --- | --- |
| Start each new copy first, wait until it's ready, then close an old one | 0 of 256 |
| Leave the settings at their defaults | 32 of 256 |
| Defaults, and the new version turns out to be broken | 235 of 256 |
| The careful plan, and the new version turns out to be broken | 0 of 256 |

Six of the 32 plans lost nobody. All six do the same two things: swap one at a time, and wait until each new copy says it's ready.

## Watch an update up close

The repo also has a page for running one update and following it second by second: which copies are running, which version visitors get, and what the cluster said at each moment. It comes with five recorded tests, so you don't need a cluster to look around.

![A broken update: two old copies keep running while the new one never gets ready](docs/images/updates.jpg)

```sh
python -m pip install -r requirements-lock.txt
python run.py --port 8912
```

Then open <http://127.0.0.1:8912/>. It needs Python 3.11 to 3.13.

The five tests are a good update, a broken one, fixing it, going back to the old version, and killing the program right after it sends an update. In that last one it comes back, sees the update already arrived, and doesn't send it twice.

**Check a file** reads a Kubernetes file and points out common problems, like running only one copy or having no health check.

To run your own updates you need Docker and Go. The [runbook](docs/RUNBOOK.md) has the steps. It makes its own small cluster and leaves any others alone.

## How it's checked

Every push starts a fresh cluster, runs the five tests for real, clicks through the page in a browser, and repeats three of the 32 escalator plans to see that they still come out the same. A separate script that shares no code with the app goes through the records and checks they add up.

```sh
python -m unittest discover -s tests
node --test
python scripts/reconcile.py
```

<details>
<summary>Good to know</summary>

- Each of the 32 plans was run once, for 32 seconds. The numbers move by a few when you repeat them.
- "Defaults" means what Kubernetes does with no readiness check and no pause before closing, for an app that stops the moment it's told to.
- The cluster is one computer. On a bigger one, news that a copy is closing takes longer to spread.
- Visitors here don't try again when something fails. Real apps often do.
- The update page checks about twice a second, so it can't see what happens in between.

</details>

More: [how it works](docs/ARCHITECTURE.md), [running it](docs/RUNBOOK.md), [what it's allowed to touch](docs/THREAT_MODEL.md), [sources and licences](docs/PROVENANCE.md), [the file checker](docs/LEGACY.md). The code is under the [MIT licence](LICENSE).
