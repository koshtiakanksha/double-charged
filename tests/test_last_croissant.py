"""Two customers, one croissant. Forgetful charges both. Careful charges only one."""
import json

import pytest

YOU = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-8888-7777-6666-555555555555"


@pytest.fixture
def cafe(shop, call, seated, monkeypatch):
    return LastCroissant(shop, call, seated, monkeypatch)


class LastCroissant:
    """Runs the queues by hand, so each test decides the order of the messages."""

    def __init__(self, shop, call, visit_id, monkeypatch):
        self.api, worker = shop
        self.call, self.visit_id = call, visit_id
        self.lanes = {
            "forgetful": (worker.naive, self.api.QUEUES[0]),
            "careful": (worker.safe, self.api.QUEUES[1]),
        }
        monkeypatch.setattr(self.api.order_flow, "MAKE_SECONDS", 0)
        monkeypatch.setattr(self.api.order_flow, "LOOK_SECONDS", 0)

    def order(self, name, key):
        status, _ = self.call("POST /visits/{id}/orders", self.visit_id, {
            "table": 3, "item": "croissant", "options": {}, "cafe": name, "key": key,
            "surprise": "last croissant"})
        assert status == 202

    def waiting(self, name):
        messages = []
        while found := self.api.sqs.receive_message(QueueUrl=self.lanes[name][1]).get("Messages"):
            messages += [m["Body"] for m in found]
        return messages

    def deliver(self, name, body):
        self.lanes[name][0]({"Records": [{"messageId": "m", "body": body}]}, None)

    def run(self, name, copies=1):
        """Both customers do each step together: both look, then both pay, and so on."""
        seen = []
        while messages := self.waiting(name):
            seen += messages
            for body in messages:
                for _ in range(copies):
                    self.deliver(name, body)
        return seen

    def look(self):
        return self.call("GET /visits/{id}", self.visit_id)[1]

    def result(self, name):
        orders = [o for o in self.look()["orders"] if o["cafe"] == name]
        return sorted((o["status"], o["charged"], o["refunded"]) for o in orders)

    def left(self, name):
        return self.look()["last_croissant"][name]


def test_forgetful_charges_both(cafe):
    cafe.order("forgetful", YOU)
    cafe.order("forgetful", OTHER)
    cafe.run("forgetful")
    assert cafe.result("forgetful") == [("made", 4, 0), ("missing", 4, 0)]
    assert cafe.left("forgetful") == -1  # sold a croissant it did not have


def test_careful_charges_only_one(cafe):
    cafe.order("careful", YOU)
    cafe.order("careful", OTHER)
    cafe.run("careful")
    assert cafe.result("careful") == [("made", 4, 0), ("sold_out", 0, 0)]
    assert cafe.left("careful") == 0


def test_careful_with_repeated_messages(cafe):
    cafe.order("careful", YOU)
    cafe.order("careful", OTHER)
    seen = cafe.run("careful", copies=2)
    for body in seen:  # very late copies
        cafe.deliver("careful", body)
    cafe.run("careful")
    assert cafe.result("careful") == [("made", 4, 0), ("sold_out", 0, 0)]
    assert cafe.left("careful") == 0


@pytest.mark.parametrize("name", ["forgetful", "careful"])
def test_one_after_the_other_is_fine_in_both(cafe, name):
    cafe.order(name, YOU)
    cafe.run(name)
    cafe.order(name, OTHER)
    cafe.run(name)
    assert cafe.result(name) == [("made", 4, 0), ("sold_out", 0, 0)]
    assert cafe.left(name) == 0


def test_the_two_cafes_do_not_share_a_croissant(cafe):
    cafe.order("forgetful", YOU)
    cafe.run("forgetful")
    cafe.order("careful", YOU)
    cafe.run("careful")
    assert cafe.result("careful") == [("made", 4, 0)]
    assert cafe.look()["stock"]["croissant"] == 3  # the normal stock is not touched


def test_both_cafes_pause_for_the_same_time(cafe, monkeypatch):
    flow = cafe.api.order_flow
    monkeypatch.setattr(flow, "LOOK_SECONDS", 2)
    delays = {}
    for name in ("forgetful", "careful"):
        cafe.order(name, YOU)
        (first,) = cafe.waiting(name)
        assert json.loads(first)["step"] == "look"
        sent = []
        with monkeypatch.context() as patch:
            patch.setattr(flow.sqs, "send_message", lambda **message: sent.append(message))
            cafe.deliver(name, first)
        delays[name] = [message["DelaySeconds"] for message in sent]
    assert delays == {"forgetful": [2], "careful": [2]}
