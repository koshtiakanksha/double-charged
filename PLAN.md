# Plan: Try to break my cafe

A virtual cafe on AWS. Two cafes get the same problem. One loses your money, the other protects it.

`[x]` = done, `[ ]` = to do. **(me)** = I do this myself. One step at a time, ticked only after I confirm it.

**Now:** Steps 5 and 6 are built, not deployed yet. I look at the page, say yes to the push, deploy, then press the robot's button once.

## Decisions I made

1. **Everything live stays:** visits, tables, menu, customizations, the order flow and "The barista drops my order".
2. **One page at the main address.** The first experiment stays at `/double-tap.html`.
3. **500 visits a day,** with at most 10 orders in each. After that, the cafe is closed until tomorrow.
4. **My Cafe takes stock before it charges.** Sold out means never charged. If something fails after payment, there is one refund.
5. **The barista needs 1 second, not 5,** so a story takes about 15 seconds.
6. **Both cafes pause for the same time** in the croissant story, so the comparison is fair.

## Rules

- The server sets every price. The browser sends only names, never a price.
- No logins, real payments or personal details.
- The amounts on the page come from rows saved in DynamoDB.
- Every problem has an automated test for both cafes.
- Normal Cafe's bugs are there on purpose. Don't fix them.
- Claude shows me the changes before pushing code.

## Step 1: Behind the scenes on AWS

- [x] Finish the panel: each AWS service lights up and says what it did, with the real rows from DynamoDB
- [x] Test it in both cafes, on laptop and phone sizes
- [x] **(me)** Look at it, then say yes to the push

**Done when:** I can point at each box and say what that service did.

## Step 2: Someone else wants the last croissant

- [x] Write the tests first: 1 croissant, 2 customers. Normal Cafe charges both, My Cafe charges 1
- [x] Start this story with only 1 croissant, and send both orders at the same time
- [x] Normal Cafe: look at the shelf, pause, then charge without looking again
- [x] My Cafe: look, pause for the same time, then take the croissant only if it is still there. Charge after that
- [x] Test repeated messages: My Cafe never charges the other customer, and its stock never goes below 0
- [x] Add the choice, a second customer and the sold out message to the page
- [ ] **(me)** Deploy, then try it on real AWS

**Done when:** on AWS, Normal Cafe sells 1 croissant to both, and My Cafe sells it once and never charges the other customer.

## Step 3: Make it easier to understand

- [x] Under the title, add: "A real AWS demo. Two cafes get the same problem. One loses your money, the other protects it."
- [x] One less choice to make: first one cafe, and since Step 5 both cafes at once
- [x] Top of the README: that same line, a space for a GIF, the live link and one small diagram
- [x] Put everything else in the README in collapsible sections
- [ ] **(me)** Check the GIF that Claude recorded

**Done when:** a friend understands the idea without my help.

## Step 4: Small live scoreboard

- [x] Count only My Cafe: orders, double charges, and items sold twice
- [x] Count from the saved rows, never from numbers the browser sends
- [x] Count each order only once, even if its message arrives twice
- [x] Show it on the page, and don't ask the server too often
- [ ] **(me)** Deploy, then compare it with the rows in DynamoDB

**Done when:** the score matches the saved rows. If a mistake ever shows up, I have found a real bug.

## Step 5: Both cafes side by side

- [ ] Both cafes play the same story at the same time, with real orders. On phones, one above the other
- [ ] New names for visitors: Normal Cafe and My Cafe. The code keeps the old names
- [ ] The real orders and mistakes, always visible. My robot's count shows after its first run
- [ ] Big buttons under "What should go wrong?". The menu and tables are behind "Change my order"
- [ ] About 15 seconds, and never a result before AWS returns it
- [ ] Each cafe prints a receipt with its real rows, a big total and one sentence on why
- [ ] What AWS does is always visible under each cafe. A slip shows which step the order is at
- [ ] Everything fits on one laptop screen. On a phone, a playing story fits on one screen
- [ ] **(me)** Look at it, say yes to the push, deploy, and time each story on real AWS

**Done when:** a friend sees the difference between the cafes in one story, without scrolling.

## Step 6: A small test robot

- [ ] A plain Python script tries one random problem per visit, then checks the saved orders, charges, refunds and stock
- [ ] It runs once a day at 09:00 UTC, or with a button. Never two at once
- [ ] Hard limits: 50 visits a day, 10 minutes per run, and it stops after 29 January 2027
- [ ] If My Cafe makes a mistake: stop, save the details, and fail the run so GitHub emails me
- [ ] Its orders are counted apart from real visitors, and only GitHub can add to its count
- [ ] **(me)** After deploying, press "Run workflow" once and check the numbers on the page

**Done when:** the robot has run by itself for a day, and the page shows its real count.

## Step 7: Automatic deploys

- [ ] GitHub Actions runs all the tests on every push
- [ ] **(me)** Create an AWS role that only the `main` branch of my repository can use. GitHub gets a short-lived sign-in, so no AWS keys are stored
- [ ] When the tests pass on `main`, GitHub deploys. After this, every push to `main` changes AWS
- [ ] **(me)** Push a small text change, and see it go live

**Done when:** a change reaches the live site without me running `cdk deploy`. Then the project is finished.

## Done

- [x] AWS account, budget alert, tests, GitHub, and the first deploy
- [x] The first double tap experiment, with its page and README
- [x] Menu and prices, visits, tables and orders
- [x] The order flow: safe to repeat, with sold out, failed payment and refund
- [x] The animated page, with "I tap Pay twice" and "The barista drops my order" in both cafes

## Monthly cost (estimate)

- **A quiet month:** under $1.
- **500 visits every day:** about $2 to $3.
- **The test robot:** about $0.20 for its 30 days.
- The $5 budget alert emails me, but it doesn't stop spending. I check the real cost after the first week.

## Maybe later

- Two people want the last table
- Declined card as a choice on the page
- Tap Pay 8 times instead of 2
- A separate score for Normal Cafe
- AWS Step Functions for the order flow
- Refund automatically when a paid order ends up in the dead-letter queue
- A demo video, and asking 3 friends to try to break it
- Lunch rush, unreadable order, control room and wall of fame
- Explain `naive` and `safe` in my own words, without looking

## If I no longer need it

I run `npx aws-cdk@2 destroy` myself, and delete the `github-deploy` stack. This also deletes the saved orders and the scoreboard.
