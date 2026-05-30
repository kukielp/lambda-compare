#!/usr/bin/env python3
import aws_cdk as cdk
from stacks.lambda_compare_stack import LambdaCompareStack

app = cdk.App()
LambdaCompareStack(app, "LambdaCompareStack")
app.synth()
