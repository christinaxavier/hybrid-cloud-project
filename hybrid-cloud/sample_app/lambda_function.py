"""Serverless version of the sample application."""
import json
import os


def handler(event, context):
    body = {
        "app": "cirrus-sample",
        "status": "ok",
        "provider": "lambda",
        "runtime": "lambda",
        "deploy_id": (event or {}).get("deploy_id", "unknown"),
        "function": os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "local"),
    }
    return {"statusCode": 200, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body)}
