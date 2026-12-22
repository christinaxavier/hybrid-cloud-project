"""Starts Jenkins jobs and turns their logs into dashboard progress."""
from __future__ import annotations

import os
import re

import requests

STAGES = ["Selection received", "Build", "Tests", "Docker image", "Deploy", "Status check"]
TIMEOUT = 8


class JenkinsError(Exception):
    """A failure with a message meant for the person using the dashboard."""


def configured() -> bool:
    return bool(os.environ.get("JENKINS_URL"))


def _base() -> str:
    return os.environ["JENKINS_URL"].rstrip("/")


def _call(method: str, path: str, **kwargs) -> requests.Response:
    auth = (os.environ.get("JENKINS_USER", ""), os.environ.get("JENKINS_TOKEN", ""))
    try:
        res = requests.request(method, f"{_base()}/{path}", timeout=TIMEOUT,
                               auth=auth if auth[0] else None, **kwargs)
    except requests.RequestException as exc:
        raise JenkinsError(f"Jenkins is not reachable at {_base()}. Is it running?") from exc
    if res.status_code in (401, 403):
        raise JenkinsError("Jenkins rejected the login. Check JENKINS_USER and JENKINS_TOKEN in .env.")
    return res


def start(job: str, params: dict) -> dict:
    """Queue a build. The returned dict identifies it for progress()."""
    res = _call("POST", f"job/{job}/buildWithParameters", data=params)
    if res.status_code == 404:
        raise JenkinsError(f"Jenkins has no job called '{job}'.")
    match = re.search(r"/queue/item/(\d+)", res.headers.get("Location", ""))
    if res.status_code != 201 or not match:
        raise JenkinsError(f"Jenkins could not start the job (HTTP {res.status_code}).")
    return {"job": job, "queue": int(match.group(1)), "build": None}


def _find_build(ref: dict) -> tuple[int | None, bool]:
    """Returns (build number, still waiting in the queue)."""
    if ref["build"]:
        return ref["build"], False
    res = _call("GET", f"queue/item/{ref['queue']}/api/json")
    if res.ok:
        item = res.json()
        if item.get("executable"):
            return item["executable"]["number"], False
        return None, not item.get("cancelled", False)
    # Jenkins forgets queue items after a few minutes; builds remember them.
    res = _call("GET", f"job/{ref['job']}/api/json", params={"tree": "builds[number,queueId]"})
    for build in res.json().get("builds", []) if res.ok else []:
        if build.get("queueId") == ref["queue"]:
            return build["number"], False
    return None, False


def parse_stages(log: str, result: str | None) -> list[dict]:
    """Work out each stage's state from the pipeline's console log.
    `result` is None while the build is running."""
    starts = {}
    for label in STAGES:
        match = re.search(r"^\[Pipeline\] \{ \(" + re.escape(label) + r"\)\s*$", log, re.M)
        if match:
            starts[label] = match.start()
    order = sorted(starts.values()) + [len(log)]
    ran, states = [], {}
    for label in STAGES:
        if label not in starts:
            states[label] = "pending" if result is None else "skipped"
            continue
        text = log[starts[label]:order[order.index(starts[label]) + 1]]
        if f'Stage "{label}" skipped due to' in text:
            states[label] = "skipped"
        else:
            states[label] = "done"
            ran.append(label)
    if ran and result is None and ran[-1] == max(starts, key=starts.get):
        states[ran[-1]] = "active"
    elif ran and result not in (None, "SUCCESS"):
        states[ran[-1]] = "failed"
    return [{"label": label, "state": states[label]} for label in STAGES]


def _failure_message(log: str, result: str) -> str:
    if result == "ABORTED":
        return "The build was stopped in Jenkins."
    for pattern in (r"^CIRRUS_ERROR: (.+)$", r"^ERROR: (.+)$"):
        found = [m.strip() for m in re.findall(pattern, log, re.M)]
        found = [m for m in found if not m.startswith("script returned exit code")]
        if found:
            return found[-1]
    return "The pipeline failed. Open the log for details."


def progress(ref: dict) -> dict:
    """Current status of a build. Records the build number in `ref`."""
    waiting = [{"label": label, "state": "pending"} for label in STAGES]
    number, queued = _find_build(ref)
    if not number:
        if queued:
            return {"status": "queued", "stages": waiting, "message": "", "url": None, "log": None}
        return {"status": "failed", "stages": waiting, "url": None, "log": None,
                "message": "The build was removed from the Jenkins queue."}
    ref["build"] = number
    path = f"job/{ref['job']}/{number}"
    info = _call("GET", f"{path}/api/json", params={"tree": "result,building"})
    if not info.ok:
        return {"status": "failed", "stages": waiting, "url": None, "log": None,
                "message": "This build no longer exists in Jenkins."}
    body = info.json()
    result = None if body["building"] else body["result"]
    console = _call("GET", f"{path}/consoleText")
    console.encoding = "utf-8"
    log = console.text.replace("\r\n", "\n")
    url = re.search(r"^CIRRUS_URL: (http\S+)$", log, re.M)
    status = "running" if result is None else ("success" if result == "SUCCESS" else "failed")
    return {"status": status, "stages": parse_stages(log, result),
            "message": _failure_message(log, result) if status == "failed" else "",
            "url": url.group(1) if url else None, "log": f"{_base()}/{path}/console"}
