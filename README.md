# Double Charged

You tap Pay twice by accident. Does the cafe charge you once or twice?

This is a live demo of a common and costly bug, running on AWS. Each try sends the same $5 coffee order twice to two cafes, and shows what each one charges. No real money is used.

**[Try the live demo](https://d93wbr7f4yw25.cloudfront.net)**

[![Two cafes get the same $5 order twice. The Forgetful Cafe charges $10. The Careful Cafe ignores the copy and charges $5.](docs/screenshot.png)](https://d93wbr7f4yw25.cloudfront.net)

| | What it does with the second copy | You pay |
|---|---|---|
| **The Forgetful Cafe** (`naive` in the code) | Charges again | $10 |
| **The Careful Cafe** (`safe` in the code) | Sees that it is a copy and ignores it | $5 |

## The bug

The same order can arrive more than once. A customer taps twice, a slow connection tries again, or the message queue delivers a message a second time. Amazon SQS standard queues promise to deliver each message *at least* once, not *exactly* once.

The Forgetful Cafe saves a new charge for every message it receives, so two copies become two charges.

## The fix

The Careful Cafe saves two things together in one DynamoDB transaction:

1. **A marker** that says "this order is handled" (the notebook in the demo). It can only be saved if it does not exist yet.
2. **The charge.**

When the second copy arrives, the marker already exists. The whole transaction fails, so no second charge is saved.

- **If two copies arrive at the same moment,** only one can save the marker, so there is still one charge.
- **If the worker crashes,** either both things were saved or neither was, so trying again is safe.
- **If something else goes wrong,** the error is raised and SQS tries again. After 3 failed tries, the message moves to a dead-letter queue instead of being lost.

This is called **idempotency**: handling the same order twice has the same result as handling it once. The code is in [`lambda/worker.py`](lambda/worker.py).

## How it works on AWS

```mermaid
flowchart LR
    you([Your browser]) -->|opens the page| cf[CloudFront] --> s3[(S3: web page)]
    you -->|sends the order| gw[API Gateway] --> api[Lambda: api]
    api -->|2 copies| q1[SQS: naive orders] --> naive[Lambda: naive]
    api -->|2 copies| q2[SQS: safe orders] --> safe[Lambda: safe]
    naive -->|2 charges| db[(DynamoDB)]
    safe -->|1 marker + 1 charge| db
```

1. **CloudFront** delivers the web page, which is stored in a private **S3** bucket.
2. **API Gateway** receives your order and passes it to the `api` **Lambda** function.
3. `api` puts two copies of the order in each **SQS** queue.
4. The `naive` and `safe` **Lambda** functions handle the copies and save the charges in **DynamoDB**.
5. The page asks `api` for the result, which it reads from DynamoDB.

Each queue also has a dead-letter queue for messages that fail 3 times. Everything is defined in Python with the AWS CDK, in [`stack.py`](stack.py).

## Run the tests

You need Python 3.13 and Node.js. The tests use a fake AWS, so they are free and need no AWS account.

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python -m pytest

## Deploy your own copy

You need an AWS account and the AWS CLI, signed in with a default region set. This creates real AWS resources. They cost very little at low use, but they are not guaranteed to be free.

1. Prepare your account (only once), then deploy:

       npx aws-cdk@2 bootstrap
       npx aws-cdk@2 deploy

2. In `web/index.html` and `web/cafe/index.html`, replace the `API` address with the `ApiUrl` that the deploy printed.
3. Deploy again, then open the `SiteUrl`.

To remove everything the demo created, run `npx aws-cdk@2 destroy`.
