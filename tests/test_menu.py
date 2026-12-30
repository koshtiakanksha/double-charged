import sys

import pytest

sys.path.insert(0, "lambda")

import menu


def test_item_prices():
    prices = {name: item["price"] for name, item in menu.ITEMS.items()}
    assert prices == {
        "coffee": 5, "latte": 6, "tea": 4,
        "hot chocolate": 5, "croissant": 4, "muffin": 4,
    }


def test_only_drinks_have_options():
    assert menu.OPTIONS == {
        "drink": {
            "size": {"small": 0, "large": 1},
            "milk": {"whole": 0, "oat": 1},
            "extra": {"none": 0, "extra shot": 1},
        },
        "food": {},
    }
    kinds = {name: item["kind"] for name, item in menu.ITEMS.items()}
    assert [name for name, kind in kinds.items() if kind == "food"] == ["croissant", "muffin"]
    assert set(kinds.values()) == {"drink", "food"}


def test_cup_names_are_all_different():
    assert menu.CUP_NAMES
    assert len(set(menu.CUP_NAMES)) == len(menu.CUP_NAMES)


def test_plain_drink_costs_the_menu_price():
    assert menu.price("coffee", {"size": "small", "milk": "whole", "extra": "none"}) == 5


def test_each_option_adds_one_dollar():
    assert menu.price("latte", {"size": "large", "milk": "whole", "extra": "none"}) == 7
    assert menu.price("latte", {"size": "small", "milk": "oat", "extra": "none"}) == 7
    assert menu.price("latte", {"size": "small", "milk": "whole", "extra": "extra shot"}) == 7
    assert menu.price("latte", {"size": "large", "milk": "oat", "extra": "extra shot"}) == 9


def test_food_needs_no_options():
    assert menu.price("croissant", {}) == 4


PLAIN = {"size": "small", "milk": "whole", "extra": "none"}


@pytest.mark.parametrize("item", ["pizza", "Coffee", "", None, 5, ["coffee"]])
def test_wrong_item_is_refused(item):
    with pytest.raises(ValueError, match="not on the menu"):
        menu.price(item, PLAIN)


@pytest.mark.parametrize("item, options", [
    ("coffee", {}),                                  # nothing chosen
    ("coffee", {"size": "small", "milk": "whole"}),  # one choice missing
    ("coffee", {**PLAIN, "syrup": "vanilla"}),       # an option we don't have
    ("coffee", None),
    ("coffee", ["size", "milk", "extra"]),
    ("croissant", PLAIN),                            # food has no options
])
def test_wrong_options_are_refused(item, options):
    with pytest.raises(ValueError, match="do not fit this item"):
        menu.price(item, options)


@pytest.mark.parametrize("size", ["huge", "", None, 0, -5, ["small"]])
def test_wrong_choice_is_refused(size):
    with pytest.raises(ValueError, match="not a choice for size"):
        menu.price("coffee", {**PLAIN, "size": size})


def test_fake_price_next_to_the_order_changes_nothing():
    sent = {"item": "coffee", "options": PLAIN, "price": 0}
    assert menu.price(sent["item"], sent["options"]) == 5


def test_fake_price_hidden_in_the_options_is_refused():
    with pytest.raises(ValueError, match="do not fit this item"):
        menu.price("coffee", {**PLAIN, "price": 0})
