"""The same thing goes wrong in both cafes. Only the Careful Cafe gets it right."""
import pytest

KEY = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def play(shop, call, seated, monkeypatch):
    """Place an order with some taps on Pay, run its cafe's queue, and return the orders."""
    api, worker = shop
    monkeypatch.setattr(api.order_flow, "MAKE_SECONDS", 0)

    def run(cafe, taps=1, copies=1, **order):
        for _ in range(taps):
            status, _ = call("POST /visits/{id}/orders", seated, {
                "table": 3, "item": "croissant", "options": {}, "cafe": cafe, "key": KEY, **order})
            assert status == 202
        lane, queue = {
            "forgetful": (worker.naive, api.QUEUES[0]), "careful": (worker.safe, api.QUEUES[1]),
        }[cafe]
        while found := api.sqs.receive_message(QueueUrl=queue).get("Messages"):
            for m in found * copies:
                lane({"Records": [{"messageId": m["MessageId"], "body": m["Body"]}]}, None)
        orders = call("GET /visits/{id}", seated)[1]["orders"]
        return [(o["status"], o["charged"], o["refunded"]) for o in orders if o["cafe"] == cafe]

    return run


def test_a_normal_order_is_the_same_in_both(play):
    assert play("forgetful") == [("made", 4, 0)]
    assert play("careful") == [("made", 4, 0)]


def test_two_taps_on_pay(play):
    assert play("forgetful", taps=2) == [("made", 4, 0), ("made", 4, 0)]
    assert play("careful", taps=2) == [("made", 4, 0)]


def test_eight_taps_on_pay(play, call, seated):
    assert play("forgetful", taps=8) == [("made", 4, 0)] * 8


def test_eight_careful_taps_take_one_item(play, call, seated):
    assert play("careful", taps=8) == [("made", 4, 0)]
    assert call("GET /visits/{id}", seated)[1]["stock"]["croissant"] == 2


def test_the_barista_drops_it(play):
    assert play("forgetful", surprise="kitchen accident") == [("dropped", 4, 0)]
    assert play("careful", surprise="kitchen accident") == [("refunded", 4, 4)]


def test_a_message_that_arrives_twice(play):
    assert play("forgetful", copies=2)[0][1] == 8
    assert play("careful", copies=2) == [("made", 4, 0)]


def test_a_very_late_tap_changes_nothing_in_the_careful_cafe(play, call, seated):
    play("careful")
    call("POST /visits/{id}/orders/{order_id}/pickup", seated, order_id=KEY)
    assert play("careful") == [("picked_up", 4, 0)]


@pytest.mark.parametrize("lane, other", [("naive", "SAFE_QUEUE"), ("safe", "NAIVE_QUEUE")])
def test_each_worker_needs_only_its_own_queue(play, monkeypatch, lane, other):
    monkeypatch.delenv(other)
    # On AWS each worker only knows its own queue, so it must never touch the other one.
    import order_flow
    order_flow.send_step("v", "o", "pay", cafe="careful" if lane == "safe" else "forgetful")
