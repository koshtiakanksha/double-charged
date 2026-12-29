# Double Charged

An interactive AWS demo of failures that cost money. Experiment 1: the same order arrives twice.

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python -m pytest
    cdk bootstrap && cdk deploy

Remove everything with `cdk destroy`.
