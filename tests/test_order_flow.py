import json

import pytest

ORDER = "POST /visits/{id}/orders"
PICK_UP = "POST /visits/{id}/orders/{order_id}/pickup"
CROISSANT = {"table": 3, "item": "croissant", "options": {}}


@pytest.fixture
def cafe(shop, call, seated, monkeypatch):
    return Cafe(shop, call, seated, monkeypatch)


class Cafe:
    """A visit with a seated customer, and a queue the test runs by hand."""

    def __init__(self, shop, call, visit_id, monkeypatch):
        self.api, self.worker = shop
        self.flow = self.api.order_flow
        self.call, self.visit_id = call, visit_id
        self.seen = []  # every message that was delivered
        monkeypatch.setattr(self.flow, "MAKE_SECONDS", 0)  # don't make the tests wait

    def order(self, **change):
        status, order = self.call(ORDER, self.visit_id, {**CROISSANT, **change})
        assert status == 202
        return order["order_id"]

    def deliver(self, body):
        self.worker.safe({"Records": [{"messageId": "m", "body": body}]}, None)

    def run_queue(self, copies=1):
        """Deliver every message, and again after a crash, until the queue is empty."""
        waiting = []
        while True:
            found = self.api.sqs.receive_message(
                QueueUrl=self.api.QUEUES[1], MaxNumberOfMessages=10).get("Messages", [])
            waiting += [m["Body"] for m in found]
            if not waiting:
                return
            body = waiting.pop(0)
            self.seen.append(body)
            for _ in range(copies):
                try:
                    self.deliver(body)
                except Crash:
                    waiting.append(body)  # SQS gives it to a worker again

    def look(self):
        return self.call("GET /visits/{id}", self.visit_id)[1]

    def statuses(self):
        return [order["status"] for order in self.look()["orders"]]

    def stock(self, item="croissant"):
        return self.look()["stock"][item]

    def empty_shelf(self):
        self.api.db.put_item(TableName="runs", Item=self.flow.visit_row(
            self.visit_id, "STOCK#croissant", left={"N": "0"}))

    def money(self, kind):
        """The amount in every CHARGE or REFUND row."""
        return [int(row["amount"]["N"]) for sk, row in self.api.load_visit(self.visit_id).items()
                if sk.startswith(kind + "#")]


class Crash(Exception):
    pass


def test_order_is_made_and_picked_up(cafe):
    order_id = cafe.order()
    assert cafe.statuses() == ["placed"]
    cafe.run_queue()
    assert cafe.statuses() == ["made"]
    assert cafe.call(PICK_UP, cafe.visit_id, order_id=order_id)[0] == 200
    assert cafe.call(PICK_UP, cafe.visit_id, order_id=order_id)[0] == 200  # a double tap is fine
    assert cafe.statuses() == ["picked_up"]
    assert cafe.money("CHARGE") == [4]
    assert cafe.money("REFUND") == []
    assert cafe.stock() == 2


def test_one_message_moves_the_order_one_step(cafe):
    order_id = cafe.order()
    seen = []
    for step in ("reserve", "pay", "make"):
        cafe.deliver(json.dumps({
            "type": "order", "visit_id": cafe.visit_id, "order_id": order_id, "step": step}))
        seen += cafe.statuses()
    assert seen == ["reserved", "paid", "made"]


def test_barista_step_is_delayed(cafe, monkeypatch):
    monkeypatch.setattr(cafe.flow, "MAKE_SECONDS", 5)
    sent = []
    monkeypatch.setattr(cafe.flow.sqs, "send_message", lambda **message: sent.append(message))
    order_id = cafe.order()
    for step in ("reserve", "pay"):
        cafe.deliver(json.dumps({
            "type": "order", "visit_id": cafe.visit_id, "order_id": order_id, "step": step}))
    steps = [(json.loads(m["MessageBody"])["step"], m["DelaySeconds"]) for m in sent]
    assert steps == [("reserve", 0), ("pay", 0), ("make", 5)]


def test_pick_up_before_it_is_ready(cafe):
    order_id = cafe.order()
    assert cafe.call(PICK_UP, cafe.visit_id, order_id=order_id)[0] == 409
    assert cafe.call(PICK_UP, cafe.visit_id, order_id="x" * 36)[0] == 404
    assert cafe.statuses() == ["placed"]


def test_sold_out_is_never_charged(cafe):
    for _ in range(4):  # there are only 3 croissants
        cafe.order()
    cafe.run_queue()
    assert sorted(cafe.statuses()) == ["made", "made", "made", "sold_out"]
    assert cafe.stock() == 0
    assert cafe.money("CHARGE") == [4, 4, 4]
    assert cafe.money("REFUND") == []


def test_naive_worker_loads_without_the_safe_queue(monkeypatch, shop):
    import importlib
    import sys
    monkeypatch.delenv("SAFE_QUEUE")
    for name in ("worker", "order_flow"):
        sys.modules.pop(name)
    importlib.import_module("worker")


def test_failed_payment_puts_the_stock_back(cafe):
    cafe.order(surprise="card declined")
    cafe.run_queue()
    assert cafe.statuses() == ["payment_failed"]
    assert cafe.money("CHARGE") == []
    assert cafe.money("REFUND") == []
    assert cafe.stock() == 3


def test_failure_after_payment_gives_one_refund(cafe):
    cafe.order(surprise="kitchen accident")
    cafe.run_queue()
    assert cafe.statuses() == ["refunded"]
    assert cafe.money("CHARGE") == [4]
    assert cafe.money("REFUND") == [4]
    assert cafe.stock() == 2


# How each story must end: surprise, stock at the start, then status, charges, refunds, stock.
ENDINGS = {
    "paid": ("none", 3, "made", [4], [], 2),
    "sold out": ("none", 0, "sold_out", [], [], 0),
    "declined": ("card declined", 3, "payment_failed", [], [], 3),
    "accident": ("kitchen accident", 3, "refunded", [4], [4], 2),
}


def begin(cafe, story):
    surprise, stock = ENDINGS[story][:2]
    if stock == 0:
        cafe.empty_shelf()
    cafe.order(surprise=surprise)


def check(cafe, story):
    status, charges, refunds, stock = ENDINGS[story][2:]
    assert cafe.statuses() == [status]
    assert cafe.money("CHARGE") == charges
    assert cafe.money("REFUND") == refunds
    assert cafe.stock() == stock


@pytest.mark.parametrize("story", ENDINGS)
def test_every_step_running_twice(cafe, story):
    begin(cafe, story)
    cafe.run_queue(copies=2)
    check(cafe, story)
    for body in list(cafe.seen):  # very late copies change nothing either
        cafe.deliver(body)
    cafe.run_queue()
    check(cafe, story)


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("story", ENDINGS)
def test_a_crash_at_any_point(cafe, story, when, monkeypatch):
    """Crash once, just before or just after the first save or send, then the second, and so on."""
    count = {"calls": 0, "crash_at": None}

    def crashing(real):
        def call(**arguments):
            count["calls"] += 1
            crash = count["calls"] == count["crash_at"]
            if crash and when == "before":
                raise Crash
            result = real(**arguments)
            if crash:
                raise Crash
            return result
        return call

    db, sqs = cafe.flow.db, cafe.flow.sqs
    real_save, real_send = db.transact_write_items, sqs.send_message
    crash_at = 0
    while True:
        crash_at += 1
        cafe.visit_id = new_visit(cafe)
        begin(cafe, story)
        count.update(calls=0, crash_at=crash_at)
        monkeypatch.setattr(db, "transact_write_items", crashing(real_save))
        monkeypatch.setattr(sqs, "send_message", crashing(real_send))
        cafe.run_queue()
        monkeypatch.setattr(db, "transact_write_items", real_save)
        monkeypatch.setattr(sqs, "send_message", real_send)
        check(cafe, story)
        if count["calls"] < crash_at:  # there was nothing left to crash
            break
    assert crash_at > 2


def new_visit(cafe):
    cafe.api.DAILY_LIMIT = "1000"
    visit_id = cafe.call("POST /visits")[1]["visit_id"]
    cafe.call("POST /visits/{id}/table", visit_id, {"table": 3, "cup_name": "Mocha"})
    return visit_id
