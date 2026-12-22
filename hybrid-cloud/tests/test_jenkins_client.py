from cirrus.jenkins_client import _failure_message, parse_stages


def block(label, body=""):
    return f"[Pipeline] stage\n[Pipeline] {{ ({label})\n{body}\n[Pipeline] }}\n"


def states(log, result):
    return [s["state"] for s in parse_stages(log, result)]


def test_running():
    log = block("Selection received") + "[Pipeline] stage\n[Pipeline] { (Build)\nworking\n"
    assert states(log, None) == ["done", "active", "pending", "pending", "pending", "pending"]


def test_failure_marks_the_stage_that_failed():
    skipped = 'Stage "{}" skipped due to earlier failure(s)'
    log = block("Selection received") + block("Build") + block("Tests", "1 failed") + "".join(
        block(s, skipped.format(s)) for s in ("Docker image", "Deploy", "Status check"))
    assert states(log, "FAILURE") == ["done", "done", "failed", "skipped", "skipped", "skipped"]


def test_lambda_skips_docker():
    log = "".join(block(s) for s in ("Selection received", "Build", "Tests"))
    log += block("Docker image", 'Stage "Docker image" skipped due to when conditional')
    log += block("Deploy") + block("Status check")
    assert states(log, "SUCCESS") == ["done", "done", "done", "skipped", "done", "done"]


def test_failure_message_prefers_our_own():
    log = "CIRRUS_ERROR: Vagrant is not installed.\nERROR: script returned exit code 1\n"
    assert _failure_message(log, "FAILURE") == "Vagrant is not installed."
    assert "Jenkins" in _failure_message("", "ABORTED")
