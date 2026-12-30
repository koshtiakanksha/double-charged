import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

import order_flow

db = boto3.client("dynamodb")
TABLE = os.environ["TABLE"]


def item(run_id, sort_key):
    return {
        "pk": {"S": f"RUN#{run_id}"},
        "sk": {"S": sort_key},
        "ttl": {"N": str(int(time.time()) + 86400)},
    }


def naive(event, context):
    """Charges every time a message arrives. This is the bug."""
    for record in event["Records"]:
        order = json.loads(record["body"])
        if order.get("type") == "order":  # a cafe order. No type means the old coffee run
            order_flow.run_forgetful_step(order)
            continue
        charge = item(order["run_id"], f"naive#CHARGE#{uuid.uuid4()}")
        db.put_item(TableName=TABLE, Item=charge)


def safe(event, context):
    """Charges once per order_id, however many copies arrive."""
    for record in event["Records"]:
        order = json.loads(record["body"])
        if order.get("type") == "order":  # a cafe order. No type means the old coffee run
            order_flow.run_step(order)
            continue
        run_id, order_id = order["run_id"], order["order_id"]
        try:
            db.transact_write_items(TransactItems=[
                {"Put": {
                    "TableName": TABLE,
                    "Item": item(run_id, f"KEY#{order_id}"),
                    "ConditionExpression": "attribute_not_exists(pk)",
                }},
                {"Put": {
                    "TableName": TABLE,
                    "Item": item(run_id, f"safe#CHARGE#{uuid.uuid4()}"),
                }},
            ])
        except ClientError as error:
            reasons = error.response.get("CancellationReasons", [])
            if not any(r.get("Code") == "ConditionalCheckFailed" for r in reasons):
                raise  # a real failure: let SQS retry it
            db.put_item(
                TableName=TABLE,
                Item=item(run_id, f"safe#IGNORED#{record['messageId']}"),
            )
