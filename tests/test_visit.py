import pytest


def test_new_visit_has_its_own_stock(call):
    status, first = call("POST /visits")
    _, second = call("POST /visits")
    assert status == 201
    assert first["tries_left"] == 10
    assert first["stock"]["croissant"] == 3
    assert first["visit_id"] != second["visit_id"]
    assert call("GET /visits/{id}", first["visit_id"]) == (200, first)


def test_visits_have_their_own_daily_limit(call):
    assert [call("POST /visits")[0] for _ in range(3)] == [201, 201, 429]
    assert call("POST /runs")[0] == 202  # the old demo still has its own 2


@pytest.mark.parametrize("visit_id", ["nope", "x" * 36, "x" * 5000])
def test_unknown_visit(call, visit_id):
    assert call("GET /visits/{id}", visit_id)[0] == 404


TAKE = "POST /visits/{id}/table"


def test_take_a_free_table(call, visit):
    status, body = call(TAKE, visit, {"table": 3, "cup_name": "Mocha"})
    assert status == 201
    assert body["tables"] == {
        "1": None, "2": None, "3": "Mocha", "4": None, "5": None, "6": None,
    }


def test_taken_table_keeps_its_first_name(call, visit):
    call(TAKE, visit, {"table": 3, "cup_name": "Mocha"})
    status, body = call(TAKE, visit, {"table": 3, "cup_name": "Hazel"})
    assert status == 409
    assert "already taken" in body["error"]
    assert call("GET /visits/{id}", visit)[1]["tables"]["3"] == "Mocha"


def test_full_cafe(call, visit):
    for number in range(1, 7):
        assert call(TAKE, visit, {"table": number, "cup_name": "Mocha"})[0] == 201
    status, body = call(TAKE, visit, {"table": 1, "cup_name": "Hazel"})
    assert status == 409
    assert "full" in body["error"]


@pytest.mark.parametrize("body", [
    None, "not json", "[]",
    {"table": 0, "cup_name": "Mocha"},
    {"table": 7, "cup_name": "Mocha"},
    {"table": "3", "cup_name": "Mocha"},
    {"table": True, "cup_name": "Mocha"},
    {"table": 3, "cup_name": "A real name"},
    {"table": 3, "cup_name": ["Mocha"]},
    {"table": 3},
])
def test_wrong_table_requests_are_refused(call, visit, body):
    assert call(TAKE, visit, body)[0] == 400
    assert not any(call("GET /visits/{id}", visit)[1]["tables"].values())


def test_no_table_without_a_visit(call):
    assert call(TAKE, "x" * 36, {"table": 3, "cup_name": "Mocha"})[0] == 404


ORDER = "POST /visits/{id}/orders"
LARGE_LATTE = {
    "table": 3, "item": "latte",
    "options": {"size": "large", "milk": "whole", "extra": "none"},
}


def test_order_is_saved_with_the_server_price(call, seated):
    status, order = call(ORDER, seated, LARGE_LATTE)
    assert status == 202
    assert order == {
        **LARGE_LATTE, "order_id": order["order_id"],
        "cup_name": "Mocha", "price": 7, "status": "placed",
        "cafe": "careful", "key": order["order_id"], "charged": 0, "refunded": 0,
    }
    visit = call("GET /visits/{id}", seated)[1]
    assert visit["orders"] == [order]
    assert visit["tries_left"] == 9


def test_fake_price_is_ignored_by_the_api(call, seated):
    assert call(ORDER, seated, {**LARGE_LATTE, "price": 0})[1]["price"] == 7


@pytest.mark.parametrize("change", [
    {"item": "pizza"},
    {"options": {}},
    {"options": {**LARGE_LATTE["options"], "price": 0}},
    {"table": 4},       # nobody sits there
    {"table": None},
    {"surprise": "free coffee"},
    {"cafe": "tea house"},
    {"surprise": "last croissant"},  # a latte is not a croissant
    {"key": "short"},
    {"key": 5},
    {"key": "#" * 36},
])
def test_wrong_orders_are_refused_and_cost_no_try(call, seated, change):
    assert call(ORDER, seated, {**LARGE_LATTE, **change})[0] == 400
    visit = call("GET /visits/{id}", seated)[1]
    assert visit["orders"] == []
    assert visit["tries_left"] == 10


def test_ten_tries_in_one_visit(call, seated):
    codes = [call(ORDER, seated, LARGE_LATTE)[0] for _ in range(11)]
    assert codes == [202] * 10 + [429]
    visit = call("GET /visits/{id}", seated)[1]
    assert len(visit["orders"]) == 10
    assert visit["tries_left"] == 0


def test_no_order_without_a_visit(call):
    assert call(ORDER, "x" * 36, LARGE_LATTE)[0] == 404
