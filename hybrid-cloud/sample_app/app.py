"""The application that Cirrus deploys. It reports where it is running."""
import os
import platform

from flask import Flask, jsonify

app = Flask(__name__)


def info() -> dict:
    return {
        "app": "cirrus-sample",
        "status": "ok",
        "provider": os.environ.get("CIRRUS_PROVIDER", "local"),
        "runtime": os.environ.get("CIRRUS_RUNTIME", "python"),
        "deploy_id": os.environ.get("CIRRUS_DEPLOY_ID", "dev"),
        "host": platform.node(),
    }


@app.get("/health")
def health():
    return jsonify(info())


@app.get("/")
def index():
    i = info()
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cirrus sample app</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;background:#f5f2ec;color:#26302f;
display:grid;place-items:center;min-height:100vh;margin:0}}main{{background:#fcfaf6;
border:1px solid #e6e0d4;border-radius:16px;padding:32px 40px}}dt{{color:#5f6b68}}
dd{{margin:0 0 10px;font-weight:600}}</style>
<main><h1>It is running.</h1><dl>
<dt>Provider</dt><dd>{i['provider']}</dd><dt>Runtime</dt><dd>{i['runtime']}</dd>
<dt>Deployment</dt><dd>{i['deploy_id']}</dd><dt>Host</dt><dd>{i['host']}</dd>
</dl></main></html>"""
