# Manifest Review

Review Linux Kubernetes Deployment configuration with paged findings and complete exports.

The review workspace places a large JSON editor beside the policy findings. A count strip distinguishes checks needing review from observed checks without presenting a security score. Filtering retains keyboard focus and uses a short transition that respects reduced-motion preferences.

## Run

Requires Python 3.11+; no third-party runtime dependencies. Clone this repository and run from its root:

```sh
python run.py
```

Open http://127.0.0.1:8000/. Use `python run.py --port 8001` to run alongside another app.
Use the built-in **Load sample** / **Load an example** action for fictional input.

The local adapter creates an empty `data/manifest-review.db`; this analysis app has no persistent tables. The data directory is ignored by Git. `--database /path/to/app.db` selects another database. Uploaded analysis input is processed in memory. No other repository or shared service is required.

## API example

`examples/request.json` contains a fictional request body and its endpoint. Browser analysis requests use `Content-Type: application/json` and `X-Page-Client: browser`; Notes requests use `X-API-Key`. All routes are local to this app.

## Architecture

The browser uses plain JavaScript and CSS, a loopback Python HTTP server validates requests, and domain functions produce the reports or transactional writes. Its database contains only this app's tables. Shared validation, CSV helpers, and visual utilities have local copies, so changes can be released independently.

## Verify

```sh
python -m unittest discover -s tests -v
python check_js.py
node --test
```

Node.js 22+ is used for frontend checks only. GitHub Actions tests Linux on Python 3.11–3.13 and Windows on Python 3.13.

## Scope

It runs on one computer. The standard-library server is not a production internet deployment. There is no multi-user authentication or tenant isolation.
