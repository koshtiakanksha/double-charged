import importlib
import json
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, "lambda")


@pytest.fixture
def shop(monkeypatch):
    for key, value in {
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "TABLE": "runs",
        "DAILY_LIMIT": "2",
    }.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="runs", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
        )
        sqs = boto3.client("sqs")
        for lane in ("NAIVE", "SAFE"):
            url = sqs.create_queue(QueueName=lane)["QueueUrl"]
            monkeypatch.setenv(f"{lane}_QUEUE", url)
        for name in ("api", "worker", "order_flow", "robot_rules"):
            sys.modules.pop(name, None)
        yield importlib.import_module("api"), importlib.import_module("worker")


@pytest.fixture
def call(shop):
    """Sends a request to the API, like the page will. Returns the status and the reply."""
    api, _ = shop

    def send(route, visit_id=None, body=None, order_id=None):
        event = {"routeKey": route, "pathParameters": {"id": visit_id, "order_id": order_id}}
        if body is not None:
            event["body"] = body if isinstance(body, str) else json.dumps(body)
        response = api.handler(event, None)
        return response["statusCode"], json.loads(response["body"])

    return send


@pytest.fixture
def visit(call):
    return call("POST /visits")[1]["visit_id"]


@pytest.fixture
def seated(call, visit):
    """A visit where Mocha already sits at table 3."""
    call("POST /visits/{id}/table", visit, {"table": 3, "cup_name": "Mocha"})
    return visit
