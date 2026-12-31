# Double Charged

An AWS demo that shows what happens when the same order arrives twice. The `naive` lane charges twice on purpose; the `safe` lane charges once. Do not "fix" the naive lane. Visitors see `naive` (also called `forgetful`) as "Normal Cafe", and `safe` (also called `careful`) as "My Cafe".

## How to work with me

- I am learning AWS. Explain each change in simple English: what changed and why.
- Make one small change at a time.
- Run the tests after every change, and tell me the result.
- Follow `PLAN.md`. Work on one step at a time, and tick it off only after I confirm it.

## Ask me first

Never run `cdk deploy`, `cdk destroy`, `cdk bootstrap`, or any other command that changes AWS without asking me first. If the GitHub variable `AUTO_DEPLOY` is `true`, a push to `main` also deploys to AWS, so ask before every push. This includes AWS CLI commands and Python scripts that create, update or delete things in AWS.

## Commands

Always use the Python in `.venv`:

    .venv/bin/python -m pytest

The tests use a fake AWS (moto), so they are safe to run and cost nothing.

## Files

- `stack.py`: the AWS resources (API Gateway, Lambda, SQS, DynamoDB)
- `lambda/api.py`: starts a run and reports its results
- `lambda/menu.py`: items, prices, options, stock and cup names
- `lambda/order_flow.py`: the cafe's order steps for both cafes, and the scoreboard
- `lambda/worker.py`: the `naive` and `safe` order handlers
- `lambda/robot_rules.py`: who counts as my test robot, and its limits on the server
- `robot.py`: the test robot that tries to break My Cafe
- `web/index.html`: the animated cafe page
- `web/double-tap.html`: the first experiment
- `.github/workflows/deploy.yml`: runs the tests on every push, and deploys `main` if `AUTO_DEPLOY` is on
- `.github/workflows/robot.yml`: runs the robot once a day, or by hand
- `github-role.yaml`: the AWS role GitHub uses to deploy
- `tests/`: the tests
