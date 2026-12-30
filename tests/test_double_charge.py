import json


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
        "surprises": api.menu.SURPRISES,
    }


def test_unknown_route_is_not_found(shop):
    api, _ = shop
    assert api.handler({"routeKey": "GET /secret"}, None)["statusCode"] == 404
