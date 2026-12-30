"""Moves a cafe order along, one small step per SQS message.

The Careful Cafe:

placed -> reserved -> paid -> made -> picked_up
   |          |         |
   |          |         +-> refunded        (money goes back)
   |          +-> payment_failed            (stock goes back)
   +-> sold_out                             (never charged)

SQS can deliver a message twice, and a worker can crash halfway. So each step saves
the order's new status together with its effect (stock, charge or refund), and only
if the order still has the old status. Running a step again then changes nothing.

The Forgetful Cafe does none of this, on purpose. See run_forgetful_step.
"""
import json
import os
import time
import uuid

import boto3
from botocore.exceptions import ClientError

db = boto3.client("dynamodb")
sqs = boto3.client("sqs")
TABLE = os.environ["TABLE"]
MAKE_SECONDS = 5  # how long the barista needs
QUEUES = {"careful": "SAFE_QUEUE", "forgetful": "NAIVE_QUEUE"}


def visit_row(visit_id, sort_key, **values):
    """One row of a visit. Everything in a visit shares the same pk."""
    return {
        "pk": {"S": f"VISIT#{visit_id}"},
        "sk": {"S": sort_key},
        "ttl": {"N": str(int(time.time()) + 86400)},
        **values,
    }


def send_step(visit_id, order_id, step, delay=0, cafe="careful"):
    sqs.send_message(
        QueueUrl=os.environ[QUEUES[cafe]],
        MessageBody=json.dumps({
            "type": "order", "visit_id": visit_id, "order_id": order_id, "step": step,
        }),
        DelaySeconds=delay,
    )


def read_order(visit_id, order_id):
    return db.get_item(
        TableName=TABLE,
        Key={"pk": {"S": f"VISIT#{visit_id}"}, "sk": {"S": f"ORDER#{order_id}"}},
        ConsistentRead=True,
    )["Item"]


def change_status(order, old, new):
    """Move the order from old to new, only if it still has the old status."""
    return {"Update": {
        "TableName": TABLE,
        "Key": {"pk": order["pk"], "sk": order["sk"]},
        "UpdateExpression": "SET #status = :new",
        "ConditionExpression": "#status = :old",
        "ExpressionAttributeNames": {"#status": "status"},
        "ExpressionAttributeValues": {":old": {"S": old}, ":new": {"S": new}},
    }}


def take_stock(order):
    """Take 1 from the stock, only if at least 1 is left."""
    return {"Update": {
        "TableName": TABLE,
        "Key": {"pk": order["pk"], "sk": {"S": f"STOCK#{order['item']['S']}"}},
        "UpdateExpression": "SET #left = #left - :one",
        "ConditionExpression": "#left >= :one",
        "ExpressionAttributeNames": {"#left": "left"},
        "ExpressionAttributeValues": {":one": {"N": "1"}},
    }}


def release_stock(order):
    return {"Update": {
        "TableName": TABLE,
        "Key": {"pk": order["pk"], "sk": {"S": f"STOCK#{order['item']['S']}"}},
        "UpdateExpression": "SET #left = #left + :one",
        "ExpressionAttributeNames": {"#left": "left"},
        "ExpressionAttributeValues": {":one": {"N": "1"}},
    }}


def money_row(order, kind):
    """A CHARGE or REFUND row. Each has its own id, so a double charge would show up."""
    visit_id = order["pk"]["S"].removeprefix("VISIT#")
    order_id = order["sk"]["S"].removeprefix("ORDER#")
    return {"Put": {
        "TableName": TABLE,
        "Item": visit_row(visit_id, f"{kind}#{order_id}#{uuid.uuid4()}", amount=order["price"]),
    }}


def save_together(*writes):
    """Save all the writes, or none. Returns the positions of any that were refused."""
    for attempt in range(4):
        try:
            db.transact_write_items(TransactItems=list(writes))
            return []
        except ClientError as error:
            codes = [r.get("Code") for r in error.response.get("CancellationReasons", [])]
            refused = [i for i, code in enumerate(codes) if code == "ConditionalCheckFailed"]
            if refused:
                return refused
            if "TransactionConflict" not in codes or attempt == 3:
                raise  # a real failure: let SQS retry it
            time.sleep(0.1 * 2 ** attempt)  # another order is using the same row


def reserve(order):
    refused = save_together(change_status(order, "placed", "reserved"), take_stock(order))
    if refused == [1]:  # the order is fine, but the stock is gone
        save_together(change_status(order, "placed", "sold_out"))


def pay(order):
    if order["surprise"]["S"] == "card declined":
        save_together(change_status(order, "reserved", "payment_failed"), release_stock(order))
        return
    save_together(change_status(order, "reserved", "paid"), money_row(order, "CHARGE"))


def make(order):
    if order["surprise"]["S"] == "kitchen accident":  # the item is ruined, so no stock returns
        save_together(change_status(order, "paid", "refunded"), money_row(order, "REFUND"))
        return
    save_together(change_status(order, "paid", "made"))


STEPS = {"reserve": reserve, "pay": pay, "make": make}


def run_step(message):
    visit_id, order_id, step = message["visit_id"], message["order_id"], message["step"]
    STEPS[step](read_order(visit_id, order_id))
    # Look at the saved status, not at what this run did. If an earlier try crashed
    # after saving, the next message was never sent, so it has to be sent now.
    status = read_order(visit_id, order_id)["status"]["S"]
    if step == "reserve" and status == "reserved":
        send_step(visit_id, order_id, "pay")
    if step == "pay" and status == "paid":
        send_step(visit_id, order_id, "make", delay=MAKE_SECONDS)


def run_forgetful_step(message):
    """The bugs, on purpose: never checks what already happened, and never refunds."""
    visit_id, order_id, step = message["visit_id"], message["order_id"], message["step"]
    order = read_order(visit_id, order_id)
    if step == "pay":
        db.put_item(**money_row(order, "CHARGE")["Put"])
        set_status(order, "paid")
        send_step(visit_id, order_id, "make", delay=MAKE_SECONDS, cafe="forgetful")
    if step == "make":
        accident = order["surprise"]["S"] == "kitchen accident"
        set_status(order, "dropped" if accident else "made")


def set_status(order, status):
    db.update_item(
        TableName=TABLE,
        Key={"pk": order["pk"], "sk": order["sk"]},
        UpdateExpression="SET #status = :new",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":new": {"S": status}},
    )


def pick_up(visit_id, order_id):
    """The customer takes the order. Returns the status it has now, or None if unknown."""
    try:
        order = read_order(visit_id, order_id)
    except KeyError:
        return None
    save_together(change_status(order, "made", "picked_up"))
    return read_order(visit_id, order_id)["status"]["S"]
