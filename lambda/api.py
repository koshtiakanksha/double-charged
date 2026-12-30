import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

import menu

db = boto3.client("dynamodb")
sqs = boto3.client("sqs")
TABLE = os.environ["TABLE"]
QUEUES = [os.environ["NAIVE_QUEUE"], os.environ["SAFE_QUEUE"]]
DAILY_LIMIT = os.environ["DAILY_LIMIT"]


def reply(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def under_daily_limit():
    try:
        db.update_item(
            TableName=TABLE,
            Key={"pk": {"S": "LIMIT"}, "sk": {"S": time.strftime("%Y-%m-%d")}},
            UpdateExpression="ADD runs :one SET #t = :ttl",
            ConditionExpression="attribute_not_exists(runs) OR runs < :max",
            ExpressionAttributeNames={"#t": "ttl"},
            ExpressionAttributeValues={
                ":one": {"N": "1"},
                ":max": {"N": DAILY_LIMIT},
                ":ttl": {"N": str(int(time.time()) + 172800)},
            },
        )
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def start_run():
    if not under_daily_limit():
        return reply(429, {"error": "The shop is closed for today. Come back tomorrow."})
    run_id = str(uuid.uuid4())
    order = json.dumps({"run_id": run_id, "order_id": "coffee-1"})
    for queue in QUEUES:
        for _ in range(2):  # the customer double-clicks
            sqs.send_message(QueueUrl=queue, MessageBody=order)
    return reply(202, {"run_id": run_id})


def get_run(run_id):
    rows = db.query(
        TableName=TABLE,
        KeyConditionExpression="pk = :pk",
        ExpressionAttributeValues={":pk": {"S": f"RUN#{run_id}"}},
        ConsistentRead=True,
    )["Items"]
    keys = [row["sk"]["S"] for row in rows]

    def count(prefix):
        return sum(key.startswith(prefix) for key in keys)

    result = {
        "naive": {"charges": count("naive#CHARGE")},
        "safe": {"charges": count("safe#CHARGE"), "ignored": count("safe#IGNORED")},
    }
    result["done"] = (
        result["naive"]["charges"] >= 2
        and result["safe"]["charges"] + result["safe"]["ignored"] >= 2
    )
    return reply(200, result)


def get_menu():
    return reply(200, {
        "items": menu.ITEMS,
        "options": menu.OPTIONS,
        "cup_names": menu.CUP_NAMES,
    })


def handler(event, context):
    if event["routeKey"] == "POST /runs":
        return start_run()
    if event["routeKey"] == "GET /menu":
        return get_menu()
    return get_run(event["pathParameters"]["id"])
