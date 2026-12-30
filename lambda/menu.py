"""The cafe's menu, options and cup names. All prices are in whole US dollars."""

ITEMS = {
    "coffee": {"price": 5, "kind": "drink"},
    "latte": {"price": 6, "kind": "drink"},
    "tea": {"price": 4, "kind": "drink"},
    "hot chocolate": {"price": 5, "kind": "drink"},
    "croissant": {"price": 4, "kind": "food"},
    "muffin": {"price": 4, "kind": "food"},
}

# What each choice adds to the price. Food has no options.
OPTIONS = {
    "drink": {
        "size": {"small": 0, "large": 1},
        "milk": {"whole": 0, "oat": 1},
        "extra": {"none": 0, "extra shot": 1},
    },
    "food": {},
}

# How many of each item a new visit starts with.
STOCK = {
    "coffee": 10,
    "latte": 10,
    "tea": 10,
    "hot chocolate": 10,
    "croissant": 3,
    "muffin": 3,
}

# What can go wrong on purpose, so visitors can see how the cafe recovers.
SURPRISES = ["none", "card declined", "kitchen accident", "last croissant"]

# Visitors pick one of these, so nobody types a real name.
CUP_NAMES = [
    "Biscuit", "Clover", "Hazel", "Maple", "Mocha", "Nutmeg",
    "Olive", "Pepper", "Pickle", "Poppy", "Sunny", "Waffles",
]


def price(item, options):
    """Work out the price from names only. Raise ValueError if a name is not on the menu."""
    if not isinstance(item, str) or item not in ITEMS:
        raise ValueError("That item is not on the menu.")
    choices = OPTIONS[ITEMS[item]["kind"]]
    if not isinstance(options, dict) or set(options) != set(choices):
        raise ValueError("Those options do not fit this item.")
    total = ITEMS[item]["price"]
    for name, choice in options.items():
        if not isinstance(choice, str) or choice not in choices[name]:
            raise ValueError(f"That is not a choice for {name}.")
        total += choices[name][choice]
    return total
