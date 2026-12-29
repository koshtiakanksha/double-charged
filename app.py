import aws_cdk as cdk
from stack import DoubleChargedStack

app = cdk.App()
DoubleChargedStack(app, "DoubleCharged")
app.synth()
