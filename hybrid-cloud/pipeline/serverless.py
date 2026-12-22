"""Public cloud: the Lambda function created by infra/aws/cirrus-stack.yaml."""
from __future__ import annotations

import io
import json
import zipfile

from botocore.exceptions import BotoCoreError, ClientError, WaiterError

from . import ec2
from .remote import APP_DIR, PipelineError, log

FUNCTION = "cirrus-function"


def package() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # Fixed permissions: Lambda needs the file to be world-readable.
        entry = zipfile.ZipInfo("lambda_function.py")
        entry.external_attr = 0o644 << 16
        z.writestr(entry, (APP_DIR / "lambda_function.py").read_bytes())
    return buf.getvalue()


def deploy() -> None:
    api = ec2.client("lambda")
    log(f"Uploading new code to {FUNCTION}")
    try:
        api.update_function_code(FunctionName=FUNCTION, ZipFile=package())
        api.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)
    except (BotoCoreError, ClientError, WaiterError) as exc:
        raise PipelineError(f"AWS refused the Lambda deployment: {exc}") from exc


def verify(deploy_id: str) -> None:
    try:
        res = ec2.client("lambda").invoke(
            FunctionName=FUNCTION, Payload=json.dumps({"deploy_id": deploy_id}).encode())
        answer = res["Payload"].read().decode()
    except (BotoCoreError, ClientError) as exc:
        raise PipelineError(f"AWS could not run the function: {exc}") from exc
    if res.get("FunctionError"):
        raise PipelineError(f"The Lambda function crashed: {answer}")
    body = json.loads(json.loads(answer)["body"])
    if body.get("status") != "ok" or body.get("deploy_id") != deploy_id:
        raise PipelineError(f"The Lambda function gave an unexpected answer: {body}")
    log(f"Healthy: {body}")
