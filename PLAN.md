# Project plan

We work on one step at a time. A step is ticked only after I confirm it.

`[x]` = done, `[ ]` = to do. **(me)** = I run this myself; Claude is blocked from it.

**Now:** Stage 6, confirm the setup steps work. Then Stage 7, agree on the croissant design.

## Stage 1: Setup

- [x] Create the Python environment (`.venv`) and install the packages
- [x] Run the tests on my Mac
- [x] Add `CLAUDE.md` with the project rules
- [x] Put the project on GitHub
- [x] Block Claude from running `cdk deploy`, `cdk destroy` and `cdk bootstrap`

**What I will learn:** how a Python project is set up, and how tests can use a fake AWS.

**How I know it worked:** the tests show `2 passed`, and the code is on GitHub.

## Stage 2: Understand worker.py

- [x] Get a simple explanation of `lambda/worker.py`
- [x] Answer interview question 1: why use one transaction?
- [x] Answer interview question 2
- [x] Answer interview question 3
- [ ] Explain `naive` and `safe` in my own words, without looking

**What I will learn:** duplicate messages, idempotency, DynamoDB transactions, retries and dead-letter queues.

**How I know it worked:** I can explain why `naive` charges twice and `safe` charges once.

## Stage 3: Connect my Mac to AWS and deploy

- [x] Install the AWS command line tool (`aws`)
- [x] Create or open my AWS account, and turn on MFA (a second sign-in check) for the root user
- [x] Set a small AWS budget with an email alert
- [x] Choose a region (`us-east-1`) and a safe way to sign in (`aws login`), not the root user's access keys
- [x] Sign in, then run `aws sts get-caller-identity` to see which account I am using
- [ ] Run `npx aws-cdk synth` to preview the AWS template without creating anything
- [x] **(me)** Run `cdk bootstrap` through `npx` (one-time setup for my account and region)
- [x] **(me)** Run `cdk deploy` through `npx`, and save the `ApiUrl` it prints

**What I will learn:** AWS accounts, sign-in, regions, cost alerts, and how CDK turns Python into AWS resources.

**How I know it worked:** the `DoubleCharged` stack shows `CREATE_COMPLETE` in CloudFormation, and I have an `ApiUrl`.

## Stage 4: Test on real AWS

- [x] Start a run by sending `POST /runs` to my `ApiUrl`
- [x] Read the result with `GET /runs/{id}`
- [x] Find the charge rows in DynamoDB
- [x] Read the worker logs in CloudWatch
- [x] Check that both dead-letter queues are empty

**What I will learn:** how a request moves through API Gateway, Lambda, SQS and DynamoDB, and where to look when something breaks.

**How I know it worked:** `naive` shows 2 charges, and `safe` shows 1 charge and 1 ignored.

## Stage 5: Publish the web page

- [x] Put my `ApiUrl` in `web/index.html`
- [x] Test the page on my Mac
- [x] Choose where to host it: AWS, with S3 (stores the page) and CloudFront (delivers it)
- [x] Review the limits that protect my bill: 500 runs a day and 10 requests a second
- [x] Add a private S3 bucket and CloudFront to `stack.py`, with a test
- [x] **(me)** Deploy again, and save the web page link it prints
- [x] Try the page on my phone
- [x] Redesign the page so someone new understands it without knowing "naive" and "safe"
- [x] **(me)** Deploy the new page and check it
- [x] Design my own cafe page
- [x] **(me)** Deploy the cafe page and check it on my Mac and phone

**What I will learn:** how to host a website with S3 and CloudFront, how a web page calls an API, what CORS is, and how to protect a public API from high costs.

**How I know it worked:** a friend can open the link, make a guess and see the result.

## Stage 6: README with a screenshot

- [x] Explain the bug and the fix in simple English
- [x] Add a small diagram of the AWS services
- [x] Add a screenshot of the working page and a link to it
- [ ] Follow the setup steps from the start to check that they work

**What I will learn:** how to present a project to employers and other developers.

**How I know it worked:** someone new understands the project in about one minute.

## Stage 7: Last croissant experiment

The idea: two customers buy the last croissant at the same moment. The naive shop sells it twice.

- [ ] Agree on the design before writing code
- [ ] Write a test that shows the naive shop selling 2 croissants when it has 1
- [ ] Build the safe version, which checks and lowers the stock in one step
- [ ] Add it to the API and the web page
- [ ] **(me)** Deploy, then test it on real AWS

**What I will learn:** race conditions and DynamoDB conditional writes.

**How I know it worked:** the naive shop sells 2, the safe shop sells 1, and the safe stock never goes below 0.

## Stage 8: Payment crash experiment

The idea: the payment goes through, but the code crashes before saving it. The retry charges the customer again.

- [ ] Agree on the design before writing code, using a fake payment service (no real money)
- [ ] Write a test that crashes after the payment, then retries
- [ ] Build the safe version, which sends the same idempotency key on every try
- [ ] Add it to the API and the web page
- [ ] **(me)** Deploy, then test it on real AWS

**What I will learn:** partial failures, safe retries, and why a database transaction cannot undo a payment made by another service.

**How I know it worked:** after a crash and a retry, the naive shop charges twice and the safe shop charges once.

## When I am finished

If I no longer need the demo online, I run `cdk destroy` myself through `npx`, so that it stops costing money. This is not a numbered step because I may want to keep the demo running.
