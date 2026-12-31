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

In the "last croissant" story, both cafes first look at the shelf and then pause for the
same time. Two customers can then both see the last one. What happens next is different.

The Forgetful Cafe does none of this, on purpose. See run_forgetful_step.
"""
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
MAKE_SECONDS = 1  # how long the barista needs
LOOK_SECONDS = 2  # the pause between looking at the shelf and taking the last croissant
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


def shelf(order):
    """The row that says how many are left. In the last croissant story, each cafe has its own."""
    if order["surprise"]["S"] == "last croissant":
        return f"LAST#{order['cafe']['S']}"
    return f"STOCK#{order['item']['S']}"


def left_on_shelf(order):
    row = db.get_item(
        TableName=TABLE,
        Key={"pk": order["pk"], "sk": {"S": shelf(order)}},
        ConsistentRead=True,
    )["Item"]
    return int(row["left"]["N"])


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
        "Key": {"pk": order["pk"], "sk": {"S": shelf(order)}},
        "UpdateExpression": "SET #left = #left - :one",
        "ConditionExpression": "#left >= :one",
        "ExpressionAttributeNames": {"#left": "left"},
        "ExpressionAttributeValues": {":one": {"N": "1"}},
    }}


def release_stock(order):
    return {"Update": {
        "TableName": TABLE,
        "Key": {"pk": order["pk"], "sk": {"S": shelf(order)}},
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


def look(order):
    if left_on_shelf(order) < 1:
        save_together(change_status(order, "placed", "sold_out"))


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


# The Careful Cafe's scoreboard. It has no ttl, so DynamoDB never deletes it.
# My test robot's orders have their own row, so they never mix with real visitors.
SCORE = {"pk": {"S": "SCORE"}, "sk": {"S": "careful"}}
ROBOT_SCORE = {"pk": {"S": "SCORE"}, "sk": {"S": "robot"}}
FINISHED = ("made", "picked_up", "sold_out", "payment_failed", "refunded")


def count_once(row, marker, score, board):
    """Add 1 to a score and mark the row, together. A marked row is never counted again."""
    save_together(
        {"Update": {
            "TableName": TABLE,
            "Key": {"pk": row["pk"], "sk": row["sk"]},
            "UpdateExpression": f"SET {marker} = :yes",
            "ConditionExpression": f"attribute_not_exists({marker})",
            "ExpressionAttributeValues": {":yes": {"BOOL": True}},
        }},
        {"Update": {
            "TableName": TABLE,
            "Key": board,
            "UpdateExpression": f"ADD {score} :one",
            "ExpressionAttributeValues": {":one": {"N": "1"}},
        }},
    )


def update_score(order):
    """Count a finished order, and look for mistakes in the rows that were really saved."""
    rows = db.query(
        TableName=TABLE,
        KeyConditionExpression="pk = :pk",
        ExpressionAttributeValues={":pk": order["pk"]},
        ConsistentRead=True,
    )["Items"]

    def count(kind, of):
        prefix = f"{kind}#{of['sk']['S'].removeprefix('ORDER#')}#"
        return sum(row["sk"]["S"].startswith(prefix) for row in rows)

    by_robot = any(row["sk"]["S"] == "VISIT" and "robot" in row for row in rows)
    board = ROBOT_SCORE if by_robot else SCORE
    count_once(order, "counted", "orders", board)
    if count("CHARGE", order) > 1:
        count_once(order, "counted_double", "double_charges", board)

    # Sold means paid for and not refunded. More sold than the shelf had is a mistake.
    sold = [row for row in rows if row["sk"]["S"].startswith("ORDER#")
            and row["cafe"]["S"] == "careful" and shelf(row) == shelf(order)
            and count("CHARGE", row) > count("REFUND", row)]
    had = 1 if order["surprise"]["S"] == "last croissant" else menu.STOCK[order["item"]["S"]]
    if len(sold) > had:
        shelf_row = {"pk": order["pk"], "sk": {"S": shelf(order)}}
        count_once(shelf_row, "counted_sold_twice", "sold_twice", board)


STEPS = {"look": look, "reserve": reserve, "pay": pay, "make": make}


def run_step(message):
    visit_id, order_id, step = message["visit_id"], message["order_id"], message["step"]
    STEPS[step](read_order(visit_id, order_id))
    # Look at the saved status, not at what this run did. If an earlier try crashed
    # after saving, the next message was never sent, so it has to be sent now.
    order = read_order(visit_id, order_id)
    status = order["status"]["S"]
    if status in FINISHED:
        update_score(order)
    if step == "look" and status == "placed":
        send_step(visit_id, order_id, "reserve", delay=LOOK_SECONDS)
    if step == "reserve" and status == "reserved":
        send_step(visit_id, order_id, "pay")
    if step == "pay" and status == "paid":
        send_step(visit_id, order_id, "make", delay=MAKE_SECONDS)


def run_forgetful_step(message):
    """The bugs, on purpose: never checks what already happened, and never refunds."""
    visit_id, order_id, step = message["visit_id"], message["order_id"], message["step"]
    order = read_order(visit_id, order_id)
    if step == "look":
        if left_on_shelf(order) < 1:
            set_status(order, "sold_out")
        else:
            send_step(visit_id, order_id, "pay", delay=LOOK_SECONDS, cafe="forgetful")
    if step == "pay":
        db.put_item(**money_row(order, "CHARGE")["Put"])
        set_status(order, "paid")
        if order["surprise"]["S"] == "last croissant":
            take_without_looking(order)
        send_step(visit_id, order_id, "make", delay=MAKE_SECONDS, cafe="forgetful")
    if step == "make":
        if order["surprise"]["S"] == "kitchen accident":
            set_status(order, "dropped")
        elif "nothing_left" in order:  # paid for, but there was nothing left to give
            set_status(order, "missing")
        else:
            set_status(order, "made")


def take_without_looking(order):
    """Take 1 from the shelf, even if it is empty. That is how it can go below 0."""
    left = db.update_item(
        TableName=TABLE,
        Key={"pk": order["pk"], "sk": {"S": shelf(order)}},
        UpdateExpression="SET #left = #left - :one",
        ExpressionAttributeNames={"#left": "left"},
        ExpressionAttributeValues={":one": {"N": "1"}},
        ReturnValues="UPDATED_NEW",
    )["Attributes"]["left"]["N"]
    if int(left) < 0:
        db.update_item(
            TableName=TABLE,
            Key={"pk": order["pk"], "sk": order["sk"]},
            UpdateExpression="SET nothing_left = :yes",
            ExpressionAttributeValues={":yes": {"BOOL": True}},
        )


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
