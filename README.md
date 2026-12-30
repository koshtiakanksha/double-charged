# Try to break my cafe

A real AWS demo. Two cafes get the same problem. One loses your money, the other protects it.

<!-- GIF: record one story on the live site, save it as docs/demo.gif, then replace the next line with
![A customer taps Pay twice. The Forgetful Cafe charges twice, the Careful Cafe charges once.](docs/demo.gif) -->
*(A short GIF of the demo goes here.)*

**[Try the live demo](https://d93wbr7f4yw25.cloudfront.net)**. No login, and no real money.

```mermaid
flowchart LR
    page([Your order]) --> gw[API Gateway] --> api[Lambda] --> queue[SQS queue] --> worker[Lambda] --> db[(DynamoDB)]
```

<details>
<summary><b>What can go wrong, and what each cafe does</b></summary>

| What goes wrong | The Forgetful Cafe | The Careful Cafe |
|---|---|---|
| You tap Pay twice | Charges you twice | Charges you once |
| The barista drops your order | Keeps your money | Gives you a refund |
| Someone else wants the last croissant | Sells it to both of you | Sells it once, and never charges the other customer |

The Forgetful Cafe is wrong on purpose. In the code it is `naive`, and the Careful Cafe is `safe`.

My first experiment, with only the double tap, is still at [`/double-tap.html`](https://d93wbr7f4yw25.cloudfront.net/double-tap.html).

</details>

<details>
<summary><b>How the Careful Cafe protects your money</b></summary>

- **Tapping twice:** both taps send the same payment key. The key is the order number, so the second tap finds the first order instead of making a new one.
- **Messages that arrive twice:** Amazon SQS standard queues deliver each message *at least* once, not *exactly* once. So each step saves the order's new status together with its effect, such as the charge, in one DynamoDB transaction. It only works if the order still has the old status. A repeated step changes nothing.
- **A crash halfway:** either everything in a step was saved or nothing was, so trying again is safe. After 3 failed tries, the message moves to a dead-letter queue.
- **Something breaks after payment:** the refund and the status "refunded" are saved together, so there is exactly one refund.
- **The last croissant:** the stock goes down only if at least 1 is left. DynamoDB checks and saves in one step, so two customers can't both get it. The charge comes after that.

Handling the same thing twice with the same result as once is called **idempotency**. The code is in [`lambda/order_flow.py`](lambda/order_flow.py).

**To be fair to both cafes:** in the croissant story, both look at the shelf, then pause for the same 2 seconds. The pause is there on purpose, to make the problem easy to see.

</details>

<details>
<summary><b>How it works on AWS</b></summary>

1. **CloudFront** delivers the web page, which is stored in a private **S3** bucket.
2. **API Gateway** receives your order and passes it to the `api` **Lambda** function, which sets the price and saves the order.
3. `api` puts a message in the **SQS** queue of the cafe you are in. Each cafe has its own queue.
4. The `naive` or `safe` **Lambda** function picks up the message, does one small step, and sends a message for the next step.
5. Everything is saved in **DynamoDB**. The page reads the amounts from there.

The panel next to the cafe shows these steps at reading speed. AWS is usually faster.

Everything is defined in Python with the AWS CDK, in [`stack.py`](stack.py).

</details>

<details>
<summary><b>Run the tests</b></summary>

You need Python 3.13 and Node.js. The tests use a fake AWS, so they are free and need no AWS account.

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python -m pytest

</details>

<details>
<summary><b>Deploy your own copy</b></summary>

You need an AWS account and the AWS CLI, signed in with a default region set. This creates real AWS resources. They cost very little at low use, but they are not guaranteed to be free.

1. Prepare your account (only once), then deploy:

       npx aws-cdk@2 bootstrap
       npx aws-cdk@2 deploy

2. In `web/index.html` and `web/double-tap.html`, replace the `API` address with the `ApiUrl` that the deploy printed.
3. Deploy again, then open the `SiteUrl`.

**Automatic deploys (optional).** [GitHub Actions](.github/workflows/deploy.yml) runs the tests on every push. Once you turn it on, it also deploys `main`. No AWS keys are stored: GitHub gets a short sign-in from AWS each time.

1. In [`github-role.yaml`](github-role.yaml), put your own owner and repository, with their GitHub ID numbers. This shows the exact text to use:

       gh api repos/{owner}/{repo}/actions/oidc/customization/sub --jq .sub_claim_prefix

2. Create the role in AWS, then save its address as a GitHub secret:

       aws cloudformation deploy --template-file github-role.yaml --stack-name github-deploy --capabilities CAPABILITY_IAM
       aws cloudformation describe-stacks --stack-name github-deploy --query "Stacks[0].Outputs[0].OutputValue" --output text | gh secret set AWS_ROLE_ARN

3. Turn it on. To turn it off again, use `false`:

       gh variable set AUTO_DEPLOY --body true

To remove everything the demo created, run `npx aws-cdk@2 destroy`. If you made the GitHub role, also run `aws cloudformation delete-stack --stack-name github-deploy`.

</details>
