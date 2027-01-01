import json
import os
import re
import time
import uuid

import boto3
from botocore.exceptions import ClientError

import menu
import order_flow
import robot_rules
from order_flow import visit_row

db = boto3.client("dynamodb")
sqs = boto3.client("sqs")
TABLE = os.environ["TABLE"]
QUEUES = [os.environ["NAIVE_QUEUE"], os.environ["SAFE_QUEUE"]]
DAILY_LIMIT = os.environ["DAILY_LIMIT"]
TABLES = 6
MAX_TRIES = 10  # orders and attacks in one visit


def reply(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def read_body(event):
    """The JSON object the browser sent, or {} if it is not one."""
    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def under_daily_limit(counter="", most=None):
    """Count one more for today. Each counter name has its own limit."""
    try:
        db.update_item(
            TableName=TABLE,
            Key={"pk": {"S": "LIMIT"}, "sk": {"S": counter + time.strftime("%Y-%m-%d")}},
            UpdateExpression="ADD runs :one SET #t = :ttl",
            ConditionExpression="attribute_not_exists(runs) OR runs < :max",
            ExpressionAttributeNames={"#t": "ttl"},
            ExpressionAttributeValues={
                ":one": {"N": "1"},
                ":max": {"N": most or DAILY_LIMIT},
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
        "surprises": menu.SURPRISES,
    })


def get_score():
    def numbers(key, *names):
        row = db.get_item(TableName=TABLE, Key=key).get("Item", {})
        return {name: int(row[name]["N"]) if name in row else 0 for name in names}

    return reply(200, {
        **numbers(order_flow.SCORE, "orders", "double_charges", "sold_twice"),
        "robot": numbers(order_flow.ROBOT_SCORE, "tries", "mistakes"),
        "robot_orders": numbers(order_flow.ROBOT_SCORE, "orders")["orders"],
    })


def start_visit():
    if not under_daily_limit("visits#"):
        return reply(429, {"error": "The cafe is closed for today. Come back tomorrow."})
    return open_visit()


def start_robot_visit(event):
    if not robot_rules.is_my_robot(event):
        return reply(403, {"error": "Only my test robot can do this."})
    if robot_rules.is_over():
        return reply(429, {"error": "The robot's test is over."})
    if not under_daily_limit("robot#", robot_rules.VISITS_A_DAY):
        return reply(429, {"error": "The robot has used all its visits for today."})
    return open_visit(robot={"BOOL": True})  # keeps its orders out of the visitors' score


def save_robot_result(event):
    """Count one finished robot visit, and whether My Cafe made a mistake in it."""
    if not robot_rules.is_my_robot(event):
        return reply(403, {"error": "Only my test robot can do this."})
    mistake = read_body(event).get("mistake")
    if type(mistake) is not bool:
        return reply(400, {"error": "Say if there was a mistake: true or false."})
    # Marking the visit and counting it are saved together, so it can't count twice.
    refused = order_flow.save_together(
        {"Update": {
            "TableName": TABLE,
            "Key": {"pk": {"S": f"VISIT#{event['pathParameters']['id']}"}, "sk": {"S": "VISIT"}},
            "UpdateExpression": "SET reported = :yes",
            "ConditionExpression": "attribute_exists(robot) AND attribute_not_exists(reported)",
            "ExpressionAttributeValues": {":yes": {"BOOL": True}},
        }},
        {"Update": {
            "TableName": TABLE,
            "Key": order_flow.ROBOT_SCORE,
            "UpdateExpression": "ADD tries :one, mistakes :mistake",
            "ExpressionAttributeValues": {":one": {"N": "1"}, ":mistake": {"N": str(int(mistake))}},
        }},
    )
    if refused:
        return reply(409, {"error": "This is not a robot visit, or it was already counted."})
    return reply(200, {"counted": True})


def open_visit(**more):
    visit_id = str(uuid.uuid4())  # random, so nobody can guess another visitor's cafe
    rows = [visit_row(visit_id, "VISIT", tries={"N": "0"}, **more)]
    for item, amount in menu.STOCK.items():
        rows.append(visit_row(visit_id, f"STOCK#{item}", left={"N": str(amount)}))
    # All rows are saved together, so a visit can never start half-built.
    db.transact_write_items(
        TransactItems=[{"Put": {"TableName": TABLE, "Item": row}} for row in rows]
    )
    return show_visit(visit_id, 201)


def load_visit(visit_id):
    """Read every row of a visit, as {sk: row}. Empty if there is no such visit."""
    if len(visit_id) != 36:
        return {}
    rows = db.query(
        TableName=TABLE,
        KeyConditionExpression="pk = :pk",
        ExpressionAttributeValues={":pk": {"S": f"VISIT#{visit_id}"}},
        ConsistentRead=True,
    )["Items"]
    return {row["sk"]["S"]: row for row in rows}


def no_visit():
    return reply(404, {"error": "We can't find that visit. Please start a new one."})


def is_table(number):
    return type(number) is int and 1 <= number <= TABLES


def show_visit(visit_id, status=200):
    rows = load_visit(visit_id)
    if not rows:
        return no_visit()
    tables = {}
    for number in range(1, TABLES + 1):
        row = rows.get(f"TABLE#{number}")
        tables[number] = row["cup_name"]["S"] if row else None  # None means free
    orders = [row for sk, row in rows.items() if sk.startswith("ORDER#")]
    orders.sort(key=lambda row: int(row["placed_at"]["N"]))
    return reply(status, {
        "visit_id": visit_id,
        "tries_left": MAX_TRIES - int(rows["VISIT"]["tries"]["N"]),
        "stock": {item: int(rows[f"STOCK#{item}"]["left"]["N"]) for item in menu.STOCK},
        "last_croissant": {
            cafe: int(rows[f"LAST#{cafe}"]["left"]["N"])
            for cafe in ("forgetful", "careful") if f"LAST#{cafe}" in rows
        },
        "tables": tables,
        "orders": [show_order(row, rows) for row in orders],
    })


def show_order(row, rows={}):
    order_id = row["sk"]["S"].removeprefix("ORDER#")

    def total(kind):
        return sum(int(money["amount"]["N"]) for sk, money in rows.items()
                   if sk.startswith(f"{kind}#{order_id}#"))

    return {
        "order_id": order_id,
        "cafe": row["cafe"]["S"],
        "key": row["key"]["S"],
        "charged": total("CHARGE"),
        "refunded": total("REFUND"),
        "table": int(row["table_number"]["N"]),
        "cup_name": row["cup_name"]["S"],
        "item": row["item"]["S"],
        "options": {name: choice["S"] for name, choice in row["options"]["M"].items()},
        "price": int(row["price"]["N"]),
        "status": row["status"]["S"],
    }


def use_a_try(visit_id):
    """Count one order or attack. False if this visit has none left."""
    try:
        db.update_item(
            TableName=TABLE,
            Key={"pk": {"S": f"VISIT#{visit_id}"}, "sk": {"S": "VISIT"}},
            UpdateExpression="ADD tries :one",
            ConditionExpression="tries < :max",
            ExpressionAttributeValues={":one": {"N": "1"}, ":max": {"N": str(MAX_TRIES)}},
        )
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def place_order(visit_id, body):
    item, options = body.get("item"), body.get("options")
    try:
        price = menu.price(item, options)  # any price the browser sends is ignored
    except ValueError as error:
        return reply(400, {"error": str(error)})
    surprise = body.get("surprise", "none")
    if surprise not in menu.SURPRISES:
        return reply(400, {"error": "Pick a surprise from the list."})
    last_one = surprise == "last croissant"
    if last_one and item != "croissant":
        return reply(400, {"error": "This story only works with a croissant."})
    cafe = body.get("cafe", "careful")
    if cafe not in ("careful", "forgetful"):
        return reply(400, {"error": "Pick one of the two cafes."})
    # Every tap on Pay for the same order sends the same key.
    key = body.get("key", str(uuid.uuid4()))
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f-]{36}", key):
        return reply(400, {"error": "That payment key is not valid."})
    rows = load_visit(visit_id)
    if not rows:
        return no_visit()
    number = body.get("table")
    if not is_table(number) or f"TABLE#{number}" not in rows:
        return reply(400, {"error": "Take a table before you order."})
    if not use_a_try(visit_id):
        return reply(429, {"error": f"You have used all {MAX_TRIES} tries for this visit."})
    # Careful: the key is the order number, so a second tap finds the same order.
    # Forgetful: ignores the key, so every tap becomes a new order.
    order_id = key if cafe == "careful" else str(uuid.uuid4())
    row = visit_row(
        visit_id, f"ORDER#{order_id}",
        table_number={"N": str(number)},
        cup_name=rows[f"TABLE#{number}"]["cup_name"],
        item={"S": item},
        options={"M": {name: {"S": choice} for name, choice in options.items()}},
        price={"N": str(price)},
        cafe={"S": cafe},
        key={"S": key},
        surprise={"S": surprise},
        status={"S": "placed"},
        placed_at={"N": str(time.time_ns())},
    )
    try:
        db.put_item(TableName=TABLE, Item=row, ConditionExpression="attribute_not_exists(pk)")
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        row = order_flow.read_order(visit_id, order_id)  # a second tap: use the first order
    if last_one:
        put_out_last_croissant(visit_id, cafe)
        first_step = "look"
    else:
        first_step = "reserve" if cafe == "careful" else "pay"
    order_flow.send_step(visit_id, order_id, first_step, cafe=cafe)
    return reply(202, show_order(row))


def put_out_last_croissant(visit_id, cafe):
    """Put 1 croissant on this cafe's shelf, only the first time someone asks for it."""
    try:
        db.put_item(
            TableName=TABLE,
            Item=visit_row(visit_id, f"LAST#{cafe}", left={"N": "1"}),
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def pick_up(visit_id, order_id):
    if len(visit_id) != 36 or len(order_id) != 36:
        return reply(404, {"error": "We can't find that order."})
    status = order_flow.pick_up(visit_id, order_id)
    if status is None:
        return reply(404, {"error": "We can't find that order."})
    if status != "picked_up":
        return reply(409, {"error": "That order is not ready to pick up."})
    return show_visit(visit_id)


def take_table(visit_id, body):
    number, cup_name = body.get("table"), body.get("cup_name")
    if not is_table(number):
        return reply(400, {"error": f"Pick a table from 1 to {TABLES}."})
    if cup_name not in menu.CUP_NAMES:
        return reply(400, {"error": "Pick a cup name from the list."})
    rows = load_visit(visit_id)
    if not rows:
        return no_visit()
    try:
        # DynamoDB checks and saves in one step, so two people can't both get the table.
        db.put_item(
            TableName=TABLE,
            Item=visit_row(visit_id, f"TABLE#{number}", cup_name={"S": cup_name}),
            ConditionExpression="attribute_not_exists(pk)",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        if all(f"TABLE#{n}" in rows for n in range(1, TABLES + 1)):
            return reply(409, {"error": "The cafe is full. Every table is taken."})
        return reply(409, {"error": f"Table {number} is already taken. Pick another one."})
    return show_visit(visit_id, 201)


# Every request the API accepts, and the function that answers it.
ROUTES = {
    "POST /runs": lambda event: start_run(),
    "GET /runs/{id}": lambda event: get_run(event["pathParameters"]["id"]),
    "GET /menu": lambda event: get_menu(),
    "GET /score": lambda event: get_score(),
    "POST /visits": lambda event: start_visit(),
    "GET /visits/{id}": lambda event: show_visit(event["pathParameters"]["id"]),
    "POST /visits/{id}/table": lambda event: take_table(
        event["pathParameters"]["id"], read_body(event)),
    "POST /visits/{id}/orders": lambda event: place_order(
        event["pathParameters"]["id"], read_body(event)),
    "POST /visits/{id}/orders/{order_id}/pickup": lambda event: pick_up(
        event["pathParameters"]["id"], event["pathParameters"]["order_id"]),
    "POST /robot/visits": start_robot_visit,
    "POST /robot/visits/{id}/result": save_robot_result,
}


def handler(event, context):
    route = ROUTES.get(event["routeKey"])
    if route is None:
        return reply(404, {"error": "Not found."})
    return route(event)
