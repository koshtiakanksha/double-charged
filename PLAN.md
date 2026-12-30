# Plan: Try to break my cafe

A virtual cafe where visitors try to make my AWS system charge them twice, or sell the same thing twice.

`[x]` = done, `[ ]` = to do. **(me)** = I run this myself. One step at a time, ticked only after I confirm it.

**Now:** the animated page is built, with the double tap and the dropped order in both cafes. Waiting for me to deploy it and try it.

## Decisions I made

1. **Private cafe, shared scoreboard.** Each visit gets its own 6 tables and stock, so visitors can't spoil it for each other.
2. **500 visits a day,** with at most 10 orders or attacks each. After that, the cafe is closed until tomorrow.
3. **SQS, Lambda and DynamoDB** run the order flow. Step Functions comes later.
4. **The visitor picks a cafe, then sees the same order in the other one.** Both bills are shown together at the end.
5. **The same pause in both cafes.** Both look, wait the same time, then try to take the item. The only difference is the protection, so the comparison is fair. The page and README say the pause is there.
6. **Menu:** coffee $5, latte $6, tea $4, hot chocolate $5, croissant $4, muffin $4. Size: small, or large +$1. Milk: whole, or oat +$1. Extra: none, or extra shot +$1. Food has no customizations.
7. **The budget alert stays at $5 a month.**
8. **The Careful Cafe reserves stock before it charges.** The steps are: placed, stock reserved, paid, made, picked up.
   - **Sold out:** the customer is told, and is never charged.
   - **Payment fails:** the stock is released, so someone else can buy it.
   - **Something fails after payment:** the customer gets a refund.
9. **One animated page at the main address.** The visitor picks what goes wrong and watches it happen. The first double tap page moves to `/double-tap.html`. This replaces the simple page from Stage 4.

## Rules

- The server sets every price. The browser sends only item and option names, never a price.
- No logins, real payments or personal details. Visitors pick a cup name from a list, and the server rejects any other name.
- Keep the daily limit and my current AWS services. Explain any new service before adding it.
- Every attack has an automated test for both cafes.
- The main scoreboard counts only the Careful Cafe. The Forgetful Cafe is shown separately.
- The first double tap page and its API keep working.

## Done

- [x] **Setup:** Python, tests, GitHub, and Claude blocked from `cdk deploy`, `cdk destroy` and `cdk bootstrap`
- [x] **Double tap experiment:** built, tested and running on AWS
- [x] **AWS account:** MFA, budget alert, `aws login`, bootstrap and first deploy
- [x] **Web page:** my cafe design on S3 and CloudFront
- [x] **README:** text, diagram, screenshot, and setup steps tested on a fresh copy
- [x] **Last croissant design** agreed. It is now attack 2.
- [ ] Still open: explain `naive` and `safe` in my own words, without looking

## What I can reuse, and what has to change

- **Reuse as it is:** the DynamoDB table, both order queues, both dead-letter queues, S3, CloudFront, and the test setup.
- **`lambda/worker.py`:** keep the coffee code. The "save a marker and the charge together" idea makes every new step safe to repeat, including reserving, releasing and refunding. Add a message type, so one worker can handle orders, croissants and tables. Messages without a type still mean the old coffee run.
- **`lambda/api.py`:** keep the daily limit code, but count new visits separately from the old demo's runs, and add the limit of 10 per visit. Today, every request that isn't `POST /runs` is treated as "read a run", so it needs a proper list of routes first.
- **`stack.py`:** add routes, and let the workers read and update rows, because today they can only add them. Let the browser send JSON, which the current CORS rule doesn't allow.
- **`web/index.html`:** The animated page is now the main page, and the first one is `web/double-tap.html`.
- **Limits to watch:** when I checked, my account could run only 10 Lambda functions at once, and the API allows about 10 requests a second for everyone together. So "tap Pay many times" is capped at 8 taps.

## Stage 1: Menu and prices

- [x] Put the menu, options and cup names in one Python file
- [x] Write a function that works out the price from item and option names
- [x] Test wrong items, wrong options and a fake price sent by the browser
- [x] Add `GET /menu`, so the page shows the same prices the server uses

**What I will learn:** why a server never trusts the browser.
**How I know it works:** a test sends a price of $0 and is still charged the real price.

## Stage 2: Visit, table and order

- [x] Give `api.py` a proper list of routes, and check that the old demo still passes its tests
- [x] Start a visit: a private cafe with 6 tables, stock and a hard-to-guess visit ID
- [x] Take a free table, using a conditional write
- [x] Place an order, with the price saved by the server

**What I will learn:** API design, and storing different kinds of data in one DynamoDB table.
**How I know it works:** tests cover taking a table, a taken table, a full cafe, the daily limit and the limit of 10 per visit.

## Stage 3: The order flow

- [x] Move an order through placed, stock reserved, paid, made and picked up, one small step at a time
- [x] Reserve stock with a conditional write. If there is none, end the order as sold out, with no charge
- [x] Make each step safe to repeat, using the marker idea from `worker.py`
- [x] Use an SQS delay for the time the barista needs
- [x] If payment fails, release the stock once, and only once
- [x] If something fails after payment, refund once, and only once
- [x] Test sold out: no charge, no refund, and stock stays at 0
- [x] Test a failed payment: no charge, and the stock goes back up by exactly 1
- [x] Test a failure after payment: 1 charge and 1 refund
- [x] Test every step running twice, and a crash between any two steps

**What I will learn:** state machines, and reserving before charging, and undoing earlier steps when a later one fails (the "saga" pattern).
**How I know it works:** every order ends in one of four ways: picked up and paid once, sold out and never charged, payment failed with the stock released, or refunded in full.

## Stage 4: A simple page for a normal visit

- [x] Build `/cafe/index.html`: pick a table, order, pay with pretend money, watch, pick up
- [x] Show clear messages for sold out ("you were not charged"), payment failed and refunded
- [x] Test it with fake replies on desktop and phone widths
- [ ] **(me)** Deploy, then complete one visit on real AWS
- [ ] Check that the old page still works

**What I will learn:** showing slow background work on a page, without asking the server too often.
**How I know it works:** I can complete a visit on my phone.

## Stage 5: Attack 1, tap Pay many times

- [ ] Write the tests first: 8 taps charge 8 times in the Forgetful Cafe and once in the Careful Cafe
- [ ] Test that 8 taps in the Careful Cafe reserve only 1 item
- [ ] Give each order one payment key, and send the same key with every tap
- [ ] Add the attack to the page, with both cafes side by side

**What I will learn:** idempotency keys, which real payment companies use.
**How I know it works:** 8 real taps on AWS give 8 charges and 1 charge.

## Stage 6: Attack 2, the last croissant

- [ ] Write the tests first: with 1 croissant and 2 customers, the Forgetful Cafe charges both and the Careful Cafe charges only 1
- [ ] Forgetful: look at the stock, pause, then charge without checking again
- [ ] Careful: look at the stock, pause for the same time, then reserve 1 only if at least 1 is still left, in one step. Charge only after that
- [ ] Test that both cafes use the same pause
- [ ] Test that the second customer is told it is sold out, with no charge and no refund, even if messages arrive twice
- [ ] Add the attack to the page

**What I will learn:** race conditions, conditional writes, and why the order of steps matters.
**How I know it works:** the Careful Cafe makes 1 charge and 0 refunds, tells the other customer it is sold out, and its stock never goes below 0.

## Stage 7: Attack 3, the last table

- [ ] Write the tests first: 2 people and 1 free table gives 2 winners in the Forgetful Cafe and 1 in the Careful Cafe
- [ ] Reuse the croissant code where it fits, with the same pause in both cafes
- [ ] Show the person who missed out a clear message
- [ ] Add the attack to the page

**What I will learn:** how booking systems avoid selling the same seat twice.
**How I know it works:** only one name is ever saved on the table in the Careful Cafe.

## Stage 8: Live scoreboard

- [ ] Main scoreboard: attempts, double charges and items sold twice, for the Careful Cafe only
- [ ] A separate, smaller count for the Forgetful Cafe, clearly labelled
- [ ] Count an item as sold only when it is paid for. Released stock and refunded orders don't count as sold twice
- [ ] Count from the rows saved in DynamoDB, never from numbers sent by the browser
- [ ] Count each attack only once, even if its message arrives twice
- [ ] Show the scoreboard on the page, refreshed every 15 seconds

**What I will learn:** safe counters, and why a scoreboard needs protection too.
**How I know it works:** the scoreboard matches the saved rows. If the main scoreboard ever shows a double charge or an item sold twice, I have found a real bug.

## Stage 9: Make it feel real, then launch

- [ ] Add the room, tables, barista steps and cup names in my cafe style
- [ ] Check keyboard use, screen readers, reduced motion and phones
- [ ] **(me)** Deploy, then run all 3 attacks on real AWS
- [ ] Check the logs, the dead-letter queues and the first week's cost
- [ ] Make it the main page, then update the README, diagram and screenshot
- [ ] Ask 3 friends to try to break it

**What I will learn:** launching safely and checking a live system.
**How I know it works:** a friend finishes a visit and an attack without my help, and can say what went wrong in the Forgetful Cafe.

## Estimated AWS cost

- **100 visits a day: under $1 a month.**
- **500 visits a day (my limit): about $2 to $3 a month.**
- **1,000 visits a day: also about $2 to $3 a month,** because only the first 500 get in. Letting all 1,000 in would cost about $4 to $6.
- **A very busy month:** if all 500 daily visitors used all 10 tries, it could reach about $6 to $9. My $5 alert would email me, but it doesn't stop spending.
- **What I assumed per visit:** 1 order and 2 or 3 attacks, about 50 API requests, 70 Lambda runs, 80 database writes, 100 database reads and 20 queue messages.
- **Even with no visitors,** Lambda keeps checking the queues. That uses roughly half to all of SQS's 1 million free requests a month, so I won't add more queues without a reason.
- **What the limits don't cover:** someone could still call the API directly to read data, up to about 10 requests a second.
- These are estimates, before tax and any free credits. I check the real cost after the first week. Asking the server for updates less often is the easiest way to lower it.

## Later

- Try AWS Step Functions for the order flow
- Card machine crash (my old "payment crash" experiment)
- Lunch rush
- Unreadable order
- Control room
- Wall of fame

## When I am finished

If I no longer need the cafe online, I run `cdk destroy` myself through `npx`. This also deletes the scoreboard.
