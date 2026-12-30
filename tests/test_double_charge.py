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
        sys.modules.pop("api", None)
        sys.modules.pop("worker", None)
        yield importlib.import_module("api"), importlib.import_module("worker")


def test_same_order_twice(shop):
    api, worker = shop
    run_id = json.loads(api.handler({"routeKey": "POST /runs"}, None)["body"])["run_id"]
    for queue, lane in zip(api.QUEUES, (worker.naive, worker.safe)):
        messages = []
        while found := api.sqs.receive_message(QueueUrl=queue).get("Messages"):
            messages += found
        assert len(messages) == 2
        for m in messages:
            lane({"Records": [{"messageId": m["MessageId"], "body": m["Body"]}]}, None)
    event = {"routeKey": "GET /runs/{id}", "pathParameters": {"id": run_id}}
    result = json.loads(api.handler(event, None)["body"])
    assert result == {
        "naive": {"charges": 2},
        "safe": {"charges": 1, "ignored": 1},
        "done": True,
    }


def test_daily_limit(shop):
    api, _ = shop
    codes = [api.handler({"routeKey": "POST /runs"}, None)["statusCode"] for _ in range(3)]
    assert codes == [202, 202, 429]


def test_menu_shows_the_prices_the_server_uses(shop):
    api, _ = shop
    response = api.handler({"routeKey": "GET /menu"}, None)
    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {
        "items": api.menu.ITEMS,
        "options": api.menu.OPTIONS,
        "cup_names": api.menu.CUP_NAMES,
    }
