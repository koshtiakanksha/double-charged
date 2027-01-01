"""A small test robot that tries to break My Cafe, once a day.

It has no AI and no AWS keys. It uses the public API like a visitor, then compares what
the cafe saved with what should be there. GitHub Actions runs it: see robot.yml.

Only GitHub can start a robot visit or report a result. For each of those two requests,
the robot asks GitHub for a signed pass that lasts a few minutes. AWS checks the pass.
"""
import http.client
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

API = "https://0ookm0q86c.execute-api.us-east-1.amazonaws.com"
AUDIENCE = "try-to-break-my-cafe-robot"  # who the pass is for. stack.py uses it too

# Hard limits. The server checks the first two again (lambda/robot_rules.py).
VISITS_A_DAY = 50
STOP_DATE = "2027-01-24"  # the last day it runs
RUN_SECONDS = 540  # GitHub also stops the run after 10 minutes

VISIT_SECONDS = 90  # how long one visit waits. A message that SQS retries needs a minute
SETTLE_SECONDS = 3  # then look again, in case a late message changes something
DETAILS_FILE = "robot-details.json"
FINISHED = ("made", "picked_up", "refunded", "sold_out", "payment_failed")


class AtLimit(Exception):
    """The site says no more for today. Stop, and don't retry."""


class CouldNotCheck(Exception):
    """The site was slow or down. That is not a mistake by My Cafe."""


class Mistake(Exception):
    """My Cafe saved something wrong. Carries the details."""


def send(method, url, body, headers, timeout):
    """One request, never repeated. Returns the status and the JSON reply."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url, data, {"content-type": "application/json", **headers}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, {}
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise CouldNotCheck(f"No usable answer ({type(error).__name__}).") from None


class Robot:
    def __init__(self):
        self.end = time.monotonic() + RUN_SECONDS

    def time_left(self):
        return self.end - time.monotonic()

    def request(self, method, url, body=None, headers={}):
        if self.time_left() <= 0:
            raise CouldNotCheck("The run was out of time.")
        status, reply = send(method, url, body, headers, min(10, self.time_left()))
        if status == 429:
            raise AtLimit()
        if status >= 400:
            path = re.sub(r"[0-9a-f-]{36}", "ID", urllib.parse.urlsplit(url).path)
            raise CouldNotCheck(f"{method} {path} answered {status}.")
        return reply

    def call(self, method, path, body=None):
        return self.request(method, API + path, body)

    def call_with_pass(self, path, body=None):
        """Only for the two robot addresses. Never print the pass."""
        address = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + AUDIENCE
        ask = {"authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]}
        github_pass = self.request("GET", address, headers=ask)["value"]
        return self.request("POST", API + path, body, {"authorization": "Bearer " + github_pass})

    def visit(self):
        """One visit, one random problem. Returns a line for the log, or raises Mistake."""
        menu = self.call("GET", "/menu")
        before = self.call_with_pass("/robot/visits")
        visit_id = before["visit_id"]
        problem = random.choice([many_taps, dropped_order, last_croissant])
        name, orders, expected = problem(menu, before)

        def together(path, bodies):
            with ThreadPoolExecutor(len(bodies)) as people:
                return list(people.map(lambda b: self.call("POST", f"/visits/{visit_id}/{path}", b), bodies))

        cups = random.sample(menu["cup_names"], 6)
        tables = sorted({order["table"] for order in orders})
        together("table", [{"table": n, "cup_name": cups[n - 1]} for n in tables])
        together("orders", orders)

        self.wait_until_finished(visit_id)
        time.sleep(SETTLE_SECONDS)
        after = self.call("GET", f"/visits/{visit_id}")
        found = what_was_saved(after, expected)
        if found != expected:
            details = {"problem": name, "expected": expected, "found": found, "sent": orders, "saved": after}
            save_details(details)  # first, in case the report fails
            try:
                self.call_with_pass(f"/robot/visits/{visit_id}/result", {"mistake": True})
            except (AtLimit, CouldNotCheck) as error:
                print("The mistake could not be added to the page.", error)
            raise Mistake(f"{name}: expected {json.dumps(expected)}, found {json.dumps(found)}")
        self.call_with_pass(f"/robot/visits/{visit_id}/result", {"mistake": False})
        return f"{name}: correct"

    def wait_until_finished(self, visit_id):
        give_up = time.monotonic() + VISIT_SECONDS
        while True:
            orders = self.call("GET", f"/visits/{visit_id}")["orders"]
            if orders and all(order["status"] in FINISHED for order in orders):
                return
            if time.monotonic() > give_up:
                steps = ", ".join(order["status"] for order in orders)
                raise CouldNotCheck(f"An order was not finished in {VISIT_SECONDS} seconds ({steps}).")
            time.sleep(1)


# ---------- The three problems ----------
# Each returns its name, the orders to send at the same moment, and what must be saved:
# one line per order as [status, charged, refunded], and how many of each item are left.

def order(item, options, table, surprise="none", key=None):
    return {"cafe": "careful", "item": item, "options": options, "table": table,
            "surprise": surprise, "key": key or str(uuid.uuid4())}


def random_item(menu):
    """A random item with random options, and what it should cost."""
    item = random.choice(sorted(menu["items"]))
    price, options = menu["items"][item]["price"], {}
    for name, choices in menu["options"][menu["items"][item]["kind"]].items():
        options[name] = random.choice(sorted(choices))
        price += choices[options[name]]
    return item, options, price


def one_less(before, item):
    return {**before["stock"], item: before["stock"][item] - 1}


def many_taps(menu, before):
    item, options, price = random_item(menu)
    taps = random.randint(2, 8)
    tap = order(item, options, random.randint(1, 6))
    return (f"{taps} taps on Pay for one {item}", [tap] * taps,
            {"orders": [["made", price, 0]], "stock": one_less(before, item)})


def dropped_order(menu, before):
    item, options, price = random_item(menu)
    return (f"a dropped {item}", [order(item, options, random.randint(1, 6), "kitchen accident")],
            {"orders": [["refunded", price, price]], "stock": one_less(before, item)})


def last_croissant(menu, before):
    people = random.randint(2, 5)
    price = menu["items"]["croissant"]["price"]
    return (f"{people} people want the last croissant",
            [order("croissant", {}, table, "last croissant") for table in range(1, people + 1)],
            {"orders": [["made", price, 0]] + [["sold_out", 0, 0]] * (people - 1),
             "stock": before["stock"], "last_croissant": 0})


def what_was_saved(visit, expected):
    found = {"orders": sorted([o["status"], o["charged"], o["refunded"]] for o in visit["orders"]),
             "stock": visit["stock"]}
    if "last_croissant" in expected:
        found["last_croissant"] = visit["last_croissant"].get("careful")
    return found


# ---------- One run ----------

def save_details(details):
    with open(DETAILS_FILE, "w") as file:
        json.dump(details, file, indent=2)


def tell(text):
    """Print a line, and put it on the run's page on GitHub."""
    print(text, flush=True)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as file:
            file.write(text + "\n\n")


def main():
    """Returns 0, or 1 to make the run fail. GitHub then sends an email."""
    if time.strftime("%Y-%m-%d", time.gmtime()) > STOP_DATE:
        tell(f"The test ended on {STOP_DATE}. Nothing to do.")
        return 0
    robot, done = Robot(), 0
    try:
        while done < VISITS_A_DAY and robot.time_left() > VISIT_SECONDS + 30:
            print(robot.visit(), flush=True)
            done += 1
    except AtLimit:
        tell(f"The site is at its limit, so the robot stopped. Finished visits: {done}. Mistakes: 0.")
        return 0
    except CouldNotCheck as error:
        tell(f"Could not check. This is not counted as a mistake. {error} Finished visits: {done}.")
        return 1
    except Mistake as error:
        tell(f"My Cafe made a mistake! {error} Correct visits before it: {done}. Details: {DETAILS_FILE}")
        return 1
    tell(f"Finished visits: {done}. Mistakes: 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
