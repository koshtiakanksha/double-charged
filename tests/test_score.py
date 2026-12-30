"""The scoreboard counts the Careful Cafe's orders once, and would notice a mistake."""
import json

import pytest

YOU = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-8888-7777-6666-555555555555"


@pytest.fixture
def cafe(shop, call, seated, monkeypatch):
    return Cafe(shop, call, seated, monkeypatch)


class Cafe:
    def __init__(self, shop, call, visit_id, monkeypatch):
        self.api, self.worker = shop
        self.flow = self.api.order_flow
        self.call, self.visit_id = call, visit_id
        monkeypatch.setattr(self.flow, "MAKE_SECONDS", 0)
        monkeypatch.setattr(self.flow, "LOOK_SECONDS", 0)

    def order(self, key=YOU, cafe="careful", surprise="none"):
        assert self.call("POST /visits/{id}/orders", self.visit_id, {
            "table": 3, "item": "croissant", "options": {}, "cafe": cafe, "key": key,
            "surprise": surprise})[0] == 202

    def run(self, copies=1):
        lanes = zip((self.worker.naive, self.worker.safe), self.api.QUEUES)
        for lane, queue in lanes:
            while found := self.api.sqs.receive_message(
                    QueueUrl=queue, MaxNumberOfMessages=10).get("Messages"):
                for m in found * copies:
                    lane({"Records": [{"messageId": m["MessageId"], "body": m["Body"]}]}, None)

    def send_again(self, step, key=YOU):
        self.worker.safe({"Records": [{"messageId": "m", "body": json.dumps({
            "type": "order", "visit_id": self.visit_id, "order_id": key, "step": step})}]}, None)

    def add_charge_by_mistake(self, key):
        order = self.flow.read_order(self.visit_id, key)
        self.api.db.put_item(**self.flow.money_row(order, "CHARGE")["Put"])

    def score(self):
        status, body = self.call("GET /score")
        assert status == 200
        return body["orders"], body["double_charges"], body["sold_twice"]


def test_score_starts_at_zero(cafe):
    assert cafe.score() == (0, 0, 0)


@pytest.mark.parametrize("surprise", ["none", "card declined", "kitchen accident"])
def test_one_order_counts_once(cafe, surprise):
    cafe.order(surprise=surprise)
    cafe.order(surprise=surprise)  # a second tap
    assert cafe.score() == (0, 0, 0)  # not finished yet
    cafe.run(copies=2)
    assert cafe.score() == (1, 0, 0)
    for step in ("reserve", "pay", "make"):  # very late copies
        cafe.send_again(step)
    assert cafe.score() == (1, 0, 0)


def test_both_customers_count_in_the_last_croissant_story(cafe):
    cafe.order(YOU, surprise="last croissant")
    cafe.order(OTHER, surprise="last croissant")
    cafe.run()
    assert cafe.score() == (2, 0, 0)


def test_the_forgetful_cafe_is_not_counted(cafe):
    cafe.order(cafe="forgetful")
    cafe.order(cafe="forgetful")
    cafe.run()
    assert cafe.score() == (0, 0, 0)


def test_a_double_charge_would_show_up_once(cafe):
    cafe.order()
    cafe.run()
    cafe.add_charge_by_mistake(YOU)
    cafe.send_again("make")
    cafe.send_again("make")
    assert cafe.score() == (1, 1, 0)


def test_an_item_sold_twice_would_show_up_once(cafe):
    cafe.order(YOU, surprise="last croissant")
    cafe.order(OTHER, surprise="last croissant")
    cafe.run()
    (loser,) = [o["order_id"] for o in cafe.call("GET /visits/{id}", cafe.visit_id)[1]["orders"]
                if o["status"] == "sold_out"]
    cafe.add_charge_by_mistake(loser)
    cafe.send_again("look", loser)
    cafe.send_again("look", loser)
    assert cafe.score() == (2, 0, 1)


def test_the_score_is_never_deleted(cafe):
    cafe.order()
    cafe.run()
    row = cafe.api.db.get_item(TableName="runs", Key=cafe.flow.SCORE)["Item"]
    assert "ttl" not in row
