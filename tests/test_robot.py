"""The test robot against the fake AWS: a good cafe, broken cafes, limits and fake passes."""
import json
import re
import threading
import time
from datetime import date

import pytest

import robot

PASS = "signed-by-github"
PROBLEMS = [robot.many_taps, robot.dropped_order, robot.last_croissant]


class Site:
    """Answers the robot's requests with the real Lambda code, like API Gateway would."""

    def __init__(self, shop):
        self.api, self.worker = shop
        self.flow, self.rules = self.api.order_flow, self.api.robot_rules
        self.claims = dict(self.rules.MY_ROBOT)
        self.sent = []  # every request to the cafe
        self.answer = {}  # {route: status}, to make the site fail
        self.lock = threading.Lock()  # the fake AWS can't do two things at once

    def send(self, method, url, body, headers, timeout):
        with self.lock:
            if url == f"https://github.test/pass?v=1&audience={robot.AUDIENCE}":
                assert headers == {"authorization": "Bearer from-github"}
                return 200, {"value": PASS}
            path = url.removeprefix(robot.API)
            for route in self.api.ROUTES:
                pattern = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", route)
                if match := re.fullmatch(pattern, f"{method} {path}"):
                    break
            else:
                raise AssertionError(f"no such address: {method} {path}")
            self.sent.append((route, body))
            # Its pass goes only to the two robot addresses.
            assert headers == ({"authorization": f"Bearer {PASS}"} if "/robot/" in path else {})
            if route in self.answer:
                return self.answer[route], {}
            if route == "GET /visits/{id}":
                self.work()
            reply = self.api.handler({
                "routeKey": route, "pathParameters": match.groupdict(), "body": json.dumps(body),
                "requestContext": {"authorizer": {"jwt": {"claims": self.claims}}},
            }, None)
            return reply["statusCode"], json.loads(reply["body"])

    def work(self):
        while found := self.api.sqs.receive_message(
                QueueUrl=self.api.QUEUES[1], MaxNumberOfMessages=10).get("Messages"):
            for m in found:
                self.worker.safe({"Records": [{"messageId": m["MessageId"], "body": m["Body"]}]}, None)

    def count(self, route):
        return sum(sent == route for sent, _ in self.sent)

    def score(self):
        return json.loads(self.api.handler({"routeKey": "GET /score"}, None)["body"])


@pytest.fixture
def site(shop, monkeypatch, tmp_path):
    site = Site(shop)
    monkeypatch.setattr(site.flow, "MAKE_SECONDS", 0)
    monkeypatch.setattr(site.flow, "LOOK_SECONDS", 0)
    monkeypatch.setattr(robot, "send", site.send)
    monkeypatch.setattr(robot, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(robot, "VISITS_A_DAY", 1)
    monkeypatch.setattr(robot, "STOP_DATE", "2999-01-01")
    monkeypatch.setattr(site.rules, "STOP_DATE", "2999-01-01")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://github.test/pass?v=1")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "from-github")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.chdir(tmp_path)
    return site


def only(monkeypatch, problem):
    """Makes the robot pick this problem, and still choose the rest at random."""
    choose = robot.random.choice
    monkeypatch.setattr(robot.random, "choice", lambda items: problem if problem in items else choose(items))


# ---------- A good cafe ----------

@pytest.mark.parametrize("problem", PROBLEMS)
def test_a_good_cafe_passes_every_problem(site, monkeypatch, tmp_path, problem):
    only(monkeypatch, problem)
    monkeypatch.setattr(robot, "VISITS_A_DAY", 4)
    assert robot.main() == 0
    assert site.score()["robot"] == {"tries": 4, "mistakes": 0}
    assert not (tmp_path / robot.DETAILS_FILE).exists()
    assert "Finished visits: 4. Mistakes: 0." in (tmp_path / "summary.md").read_text()


def test_the_number_of_taps_and_people(site):
    menu = json.loads(site.api.get_menu()["body"])
    before = {"stock": site.api.menu.STOCK}
    taps = {len(robot.many_taps(menu, before)[1]) for _ in range(300)}
    people = {len(robot.last_croissant(menu, before)[1]) for _ in range(300)}
    assert (taps, people) == (set(range(2, 9)), set(range(2, 6)))


def test_taps_share_one_key_and_people_do_not(site):
    menu = json.loads(site.api.get_menu()["body"])
    before = {"stock": site.api.menu.STOCK}
    assert len({tap["key"] for tap in robot.many_taps(menu, before)[1]}) == 1
    people = robot.last_croissant(menu, before)[1]
    assert len({p["key"] for p in people}) == len({p["table"] for p in people}) == len(people)


# ---------- A cafe that is broken on purpose ----------

def charge_twice(flow):
    def pay(order):
        flow.save_together(flow.change_status(order, "reserved", "paid"),
                           flow.money_row(order, "CHARGE"), flow.money_row(order, "CHARGE"))
    return "pay", pay


def forget_the_refund(flow):
    return "make", lambda order: flow.save_together(flow.change_status(order, "paid", "refunded"))


def sell_without_looking(flow):
    def reserve(order):
        flow.save_together(flow.change_status(order, "placed", "reserved"))
        flow.take_without_looking(order)
    return "reserve", reserve


@pytest.mark.parametrize("problem, bug", [
    (robot.many_taps, charge_twice),
    (robot.dropped_order, forget_the_refund),
    (robot.last_croissant, sell_without_looking),
])
def test_the_robot_notices_a_mistake_and_stops(site, monkeypatch, tmp_path, problem, bug):
    only(monkeypatch, problem)
    monkeypatch.setattr(robot, "VISITS_A_DAY", 5)
    monkeypatch.setitem(site.flow.STEPS, *bug(site.flow))
    assert robot.main() == 1  # GitHub sends an email
    assert site.count("POST /robot/visits") == 1  # stopped after the first one
    assert site.score()["robot"] == {"tries": 1, "mistakes": 1}
    details = json.loads((tmp_path / robot.DETAILS_FILE).read_text())
    assert details["expected"] != details["found"]
    assert details["saved"]["orders"]
    assert "My Cafe made a mistake!" in (tmp_path / "summary.md").read_text()


def test_the_robot_notices_a_new_order_for_every_tap(site, monkeypatch):
    only(monkeypatch, robot.many_taps)
    place_order = site.api.place_order
    monkeypatch.setattr(site.api, "place_order", lambda visit_id, body: place_order(
        visit_id, {k: v for k, v in body.items() if k != "key"}))
    assert robot.main() == 1
    assert site.score()["robot"] == {"tries": 1, "mistakes": 1}


def test_details_are_kept_when_the_report_fails(site, monkeypatch, tmp_path):
    only(monkeypatch, robot.dropped_order)
    monkeypatch.setitem(site.flow.STEPS, *forget_the_refund(site.flow))
    site.answer["POST /robot/visits/{id}/result"] = 500
    assert robot.main() == 1
    assert (tmp_path / robot.DETAILS_FILE).exists()
    assert "My Cafe made a mistake!" in (tmp_path / "summary.md").read_text()


# ---------- Limits ----------

def test_the_limits_in_the_code(shop):
    rules = shop[0].robot_rules
    assert (robot.VISITS_A_DAY, robot.RUN_SECONDS, robot.STOP_DATE) == (50, 540, "2027-01-24")
    assert (rules.VISITS_A_DAY, rules.STOP_DATE) == ("50", "2027-01-24")
    assert (date.fromisoformat(robot.STOP_DATE) - date(2026, 12, 30)).days == 25


def test_the_server_allows_50_robot_visits_a_day_in_all_runs_together(site, monkeypatch):
    start = lambda: site.send("POST", robot.API + "/robot/visits", None, {"authorization": f"Bearer {PASS}"}, 1)[0]
    assert [start() for _ in range(49)] == [201] * 49
    monkeypatch.setattr(robot, "VISITS_A_DAY", 50)
    assert robot.main() == 0  # one more visit, then the site says stop
    assert site.score()["robot"] == {"tries": 1, "mistakes": 0}
    assert site.count("POST /robot/visits") == 49 + 2  # asked once more, and did not retry
    assert site.api.start_visit()["statusCode"] == 201  # visitors have their own limit


@pytest.mark.parametrize("route", ["GET /menu", "POST /robot/visits", "POST /visits/{id}/orders", "GET /visits/{id}"])
def test_at_the_limit_it_stops_without_a_retry(site, monkeypatch, route):
    only(monkeypatch, robot.dropped_order)
    monkeypatch.setattr(robot, "VISITS_A_DAY", 5)
    site.answer[route] = 429
    assert robot.main() == 0
    assert site.count(route) == 1
    assert site.score()["robot"] == {"tries": 0, "mistakes": 0}


def test_nothing_happens_after_the_stop_date(site, monkeypatch):
    monkeypatch.setattr(robot, "STOP_DATE", "2020-01-01")
    assert robot.main() == 0
    assert site.sent == []


def test_the_server_also_knows_the_stop_date(site, monkeypatch):
    monkeypatch.setattr(site.rules, "STOP_DATE", "2020-01-01")
    assert robot.main() == 0
    assert site.count("POST /robot/visits") == 1
    assert site.score()["robot"] == {"tries": 0, "mistakes": 0}


def test_it_still_runs_on_the_stop_date(site, monkeypatch):
    today = time.strftime("%Y-%m-%d", time.gmtime())
    monkeypatch.setattr(robot, "STOP_DATE", today)
    monkeypatch.setattr(site.rules, "STOP_DATE", today)
    assert robot.main() == 0
    assert site.score()["robot"]["tries"] == 1


def test_no_new_visit_starts_near_the_end_of_the_run(site, monkeypatch):
    monkeypatch.setattr(robot, "RUN_SECONDS", robot.VISIT_SECONDS)
    assert robot.main() == 0
    assert site.sent == []


def test_no_request_is_sent_after_the_end_of_the_run(site, monkeypatch):
    monkeypatch.setattr(robot, "RUN_SECONDS", 0)
    with pytest.raises(robot.CouldNotCheck):
        robot.Robot().call("GET", "/menu")
    assert site.sent == []


# ---------- A slow or broken site is not a mistake ----------

@pytest.mark.parametrize("route", ["GET /menu", "POST /robot/visits", "POST /visits/{id}/table", "POST /visits/{id}/orders"])
def test_an_error_fails_the_run_but_is_not_a_mistake(site, monkeypatch, tmp_path, route):
    only(monkeypatch, robot.dropped_order)
    site.answer[route] = 500
    assert robot.main() == 1
    assert site.score()["robot"] == {"tries": 0, "mistakes": 0}
    summary = (tmp_path / "summary.md").read_text()
    assert "Could not check" in summary
    assert not re.search(r"[0-9a-f-]{36}", summary)  # the log is public, so no visit ids


def test_an_order_that_never_finishes_is_not_a_mistake(site, monkeypatch, tmp_path):
    monkeypatch.setattr(site, "work", lambda: None)
    monkeypatch.setattr(robot, "VISIT_SECONDS", 0)
    assert robot.main() == 1
    assert "not finished" in (tmp_path / "summary.md").read_text()
    assert site.score()["robot"] == {"tries": 0, "mistakes": 0}


# ---------- Nobody else can change the robot's count ----------

FAKE = [
    {"sub": "repo:someone@1/double-charged@2:ref:refs/heads/main"},
    {"sub": "repo:koshtiakanksha@97248384/double-charged@1516158448:pull_request"},
    {"workflow_ref": "koshtiakanksha/double-charged/.github/workflows/deploy.yml@refs/heads/main"},
    {"sub": None}, {"workflow_ref": None},
]


@pytest.mark.parametrize("wrong", FAKE)
def test_a_pass_from_anyone_else_is_refused(site, wrong):
    headers = {"authorization": f"Bearer {PASS}"}
    visit_id = site.send("POST", robot.API + "/robot/visits", None, headers, 1)[1]["visit_id"]
    site.claims.update(wrong)
    result = f"{robot.API}/robot/visits/{visit_id}/result"
    assert site.send("POST", robot.API + "/robot/visits", None, headers, 1)[0] == 403
    assert site.send("POST", result, {"mistake": True}, headers, 1)[0] == 403
    assert site.score()["robot"] == {"tries": 0, "mistakes": 0}


def test_no_pass_is_refused(call, visit):
    assert call("POST /robot/visits")[0] == 403
    assert call("POST /robot/visits/{id}/result", visit, {"mistake": False})[0] == 403


def test_a_result_counts_once_and_only_for_a_robot_visit(site):
    headers = {"authorization": f"Bearer {PASS}"}

    def report(visit_id, body):
        return site.send("POST", f"{robot.API}/robot/visits/{visit_id}/result", body, headers, 1)[0]

    visitor = json.loads(site.api.start_visit()["body"])["visit_id"]
    assert report(visitor, {"mistake": True}) == 409
    assert report("no-such-visit", {"mistake": True}) == 409
    mine = site.send("POST", robot.API + "/robot/visits", None, headers, 1)[1]["visit_id"]
    for wrong in ({}, {"mistake": "yes"}, {"mistake": 1}, None):
        assert report(mine, wrong) == 400
    assert [report(mine, {"mistake": False}) for _ in range(2)] == [200, 409]
    assert site.score()["robot"] == {"tries": 1, "mistakes": 0}


def test_robot_orders_and_visitor_orders_are_counted_apart(site, call, seated, monkeypatch):
    only(monkeypatch, robot.many_taps)  # many taps, but one order
    call("POST /visits/{id}/orders", seated, {"table": 3, "item": "tea", "options": {
        "size": "small", "milk": "whole", "extra": "none"}})
    site.work()
    assert site.score()["orders"] == 1
    assert robot.main() == 0
    score = site.score()
    assert (score["orders"], score["double_charges"], score["sold_twice"]) == (1, 0, 0)
    assert score["robot"] == {"tries": 1, "mistakes": 0}
    assert score["robot_orders"] == 1  # the page adds this to the visitors' orders


def test_robot_mistakes_do_not_reach_the_visitors_score(site, monkeypatch):
    only(monkeypatch, robot.many_taps)
    monkeypatch.setitem(site.flow.STEPS, *charge_twice(site.flow))
    assert robot.main() == 1
    score = site.score()
    assert (score["orders"], score["double_charges"], score["sold_twice"]) == (0, 0, 0)
