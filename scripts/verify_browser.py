"""Hosted CI browser workflow; local interactive QA is separately performed in a local browser."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "evidence/ci-browser"
URL = "http://127.0.0.1:8912"


def get(path):
    with urllib.request.urlopen(URL + path, timeout=4) as response:
        return json.load(response)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    log = (OUTPUT / "server.log").open("wb")
    process = subprocess.Popen(
        [sys.executable, "run.py", "--live", "--port", "8912"],
        cwd=ROOT,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    checks, errors, captures = [], [], []
    try:
        for attempt in range(60):
            try:
                get("/api/delivery/state")
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Owned preview did not start")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                record_video_dir=str(OUTPUT / "video"),
                record_video_size={"width": 1440, "height": 1000},
            )
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: (
                    errors.append(message.text) if message.type == "error" else None
                ),
            )
            page.goto(URL)
            expect(page.locator("#controller-condition")).to_have_text(
                "ProgressDeadlineExceeded"
            )
            expect(page.locator(".pod.ready")).to_have_count(2)
            expect(page.locator(".pod.unready")).to_have_count(1)
            checks.append(
                "Actual failed rollout: two ready baseline Pods and one unready replacement"
            )
            page.screenshot(path=str(OUTPUT / "readiness-failure.png"))
            captures.append("readiness-failure.png")
            page.locator(".pod.unready").click()
            expect(page.locator("#pod-details")).to_contain_text("Runtime image ID")
            expect(page.locator("#pod-details")).to_contain_text("sha256:")
            page.locator('[data-close="pod-dialog"]').click()
            page.locator("#inspect-json").click()
            expect(page.locator("#source-json")).to_contain_text(
                "ProgressDeadlineExceeded"
            )
            page.locator('[data-close="source-dialog"]').click()
            checks.append(
                "Pod identity and source event inspectors expose actual evidence"
            )
            page.locator("#cursor").focus()
            page.locator("#cursor").press("Home")
            expect(page.locator("#cursor-label")).to_contain_text("1 /")
            page.locator("#latest").click()
            checks.append("Scrubber selects first and latest observations")
            expected_export = get(page.locator("#export").get_attribute("href"))
            with page.expect_download() as event:
                page.locator("#export").click()
            destination = OUTPUT / "browser-export.json"
            event.value.save_as(destination)
            if json.loads(destination.read_text(encoding="utf-8")) != expected_export:
                raise AssertionError("Saved export differs from the HTTP object")
            checks.append(
                "Actual saved browser export exactly matches the operation and hash chain"
            )
            page.locator("#qualification-tab").click()
            expect(page.locator(".qualification-row")).to_have_count(5)
            page.screenshot(path=str(OUTPUT / "qualification.png"))
            captures.append("qualification.png")
            page.locator("#rollout-tab").click()
            page.locator("#new-operation").click()
            page.locator('input[name="release"][value="v2-unready"]').check()
            page.get_by_role("button", name="Apply and observe", exact=True).click()
            expect(page.locator("#operation-status")).to_contain_text(
                "observing", timeout=15000
            )
            page.locator("#stop-observer").click()
            expect(page.locator("#operation-status")).to_contain_text(
                "cancelled", timeout=12000
            )
            checks.append(
                "Live controlled rollout stops local observation without automatic rollback"
            )
            page.screenshot(path=str(OUTPUT / "cancelled-observation.png"))
            captures.append("cancelled-observation.png")
            page.locator("#new-operation").click()
            page.locator('input[name="release"][value="v1"]').check()
            page.get_by_role("button", name="Apply and observe", exact=True).click()
            expect(page.locator("#operation-status")).to_contain_text(
                "succeeded", timeout=40000
            )
            checks.append("Actual UI delivery restores v1 after cancellation")
            page.set_viewport_size({"width": 390, "height": 844})
            if page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            ):
                raise AssertionError("390px rollout page has horizontal overflow")
            page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
            captures.append("mobile.png")
            if not page.evaluate(
                "document.fonts.check('16px Atkinson') && document.fonts.check('18px Unbounded')"
            ):
                raise AssertionError("Locally bundled fonts did not load")
            checks.append("390px layout has no page overflow and both fonts load")
            page.goto(URL + "/legacy")
            page.locator("#sample").click()
            page.locator("#run").click()
            expect(page.locator("#manifest-findings")).to_contain_text(
                "matching checks"
            )
            checks.append("Preserved static manifest review runs")
            video = page.video
            context.close()
            retained_video = OUTPUT / "workflow.webm"
            Path(video.path()).replace(retained_video)
            # This controlled response fixture is outside the actual-data recording.
            fixture_context = browser.new_context()
            fixture = fixture_context.new_page()
            fixture.on("pageerror", lambda error: errors.append(str(error)))

            def poison(route):
                response = route.fetch()
                value = response.json()
                for observation in value.get("observations", []):
                    if observation["pods"]:
                        observation["pods"][0][
                            "name"
                        ] = '<img src=x onerror="globalThis.injected=true">'
                route.fulfill(response=response, json=value)

            fixture.route("**/api/delivery/operations/*", poison)
            fixture.goto(URL)
            expect(fixture.locator(".pod").first).to_be_visible()
            if (
                fixture.evaluate("globalThis.injected === true")
                or fixture.locator("img").count()
            ):
                raise AssertionError("Untrusted display text was parsed as HTML")
            checks.append(
                "Separate controlled response renders HTML-looking Pod text without execution"
            )
            fixture_context.close()
            browser.close()
        if errors:
            raise AssertionError(
                "Unexpected browser JavaScript errors: " + repr(errors)
            )
        report = {
            "executed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "status": "passed",
            "checks": checks,
            "unexpected_js_errors": errors,
            "screenshots": captures,
            "source_sha": os.environ.get("GITHUB_SHA"),
            "run_url": f"https://github.com/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{os.environ.get('GITHUB_RUN_ID')}",
            "recording": {
                "file": "workflow.webm",
                "sha256": hashlib.sha256(retained_video.read_bytes()).hexdigest(),
                "bytes": retained_video.stat().st_size,
            },
            "scope": "Actual Chromium/local Kubernetes workflow. Separate nonrecorded response fixture tests text rendering. No real-device or production coverage.",
        }
        (OUTPUT / "workflow.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(report, indent=2))
    except BaseException as error:
        (OUTPUT / "workflow-failure.json").write_text(
            json.dumps(
                {
                    "status": "failed",
                    "error": str(error),
                    "completed_checks": checks,
                    "unexpected_js_errors": errors,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        raise
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    main()
