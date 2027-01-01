"""Who may count as my test robot, and how often it may visit."""
import time

VISITS_A_DAY = "50"
STOP_DATE = "2027-01-24"  # the last day it may visit

# GitHub signs a pass for each run, and API Gateway checks that signature.
# But every GitHub user can get a signed pass, so these lines must match too:
# my repository (with its ID numbers), its main branch, and this one workflow.
MY_ROBOT = {
    "sub": "repo:koshtiakanksha@97248384/double-charged@1516158448:ref:refs/heads/main",
    "workflow_ref": "koshtiakanksha/double-charged/.github/workflows/robot.yml@refs/heads/main",
}


def is_my_robot(event):
    """Reads the pass that API Gateway has already checked. No pass means no."""
    authorizer = event.get("requestContext", {}).get("authorizer", {})
    claims = authorizer.get("jwt", {}).get("claims", {})
    return all(claims.get(name) == value for name, value in MY_ROBOT.items())


def is_over():
    return time.strftime("%Y-%m-%d", time.gmtime()) > STOP_DATE
