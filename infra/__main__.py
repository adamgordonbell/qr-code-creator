"""Deploy the QR Code Creator Flask app to AWS Lambda with a Function URL."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile

import pulumi
import pulumi_aws as aws

# ---------------------------------------------------------------------------
# Build the Lambda deployment package
# ---------------------------------------------------------------------------
# Install the app's pip dependencies into a temporary directory alongside
# app.py, then point Pulumi at that directory as a FileArchive.  This runs
# at program-evaluation time so the archive is ready before any resources
# are created.

SERVICE_DIR = os.path.join(os.path.dirname(__file__), "..", "service")
REQUIREMENTS = os.path.join(SERVICE_DIR, "requirements.txt")
APP_PY = os.path.join(SERVICE_DIR, "app.py")

PACKAGE_DIR = os.path.join(tempfile.gettempdir(), "qr_lambda_package")

# Always rebuild to keep the package fresh.
if os.path.exists(PACKAGE_DIR):
    shutil.rmtree(PACKAGE_DIR)
os.makedirs(PACKAGE_DIR)

subprocess.check_call(
    [
        "pip",
        "install",
        "--platform",
        "manylinux2014_x86_64",
        "--only-binary=:all:",
        "--target",
        PACKAGE_DIR,
        "-r",
        REQUIREMENTS,
    ],
    stdout=subprocess.DEVNULL,
)

shutil.copy2(APP_PY, PACKAGE_DIR)

# Compute a hash of the package contents so Pulumi detects changes.
_hash = hashlib.sha256()
for root, _dirs, files in os.walk(PACKAGE_DIR):
    for f in sorted(files):
        fp = os.path.join(root, f)
        _hash.update(fp.encode())
        with open(fp, "rb") as fh:
            _hash.update(fh.read())
package_hash = _hash.hexdigest()

# ---------------------------------------------------------------------------
# IAM Role for Lambda
# ---------------------------------------------------------------------------

assume_role_policy = json.dumps(
    {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRole",
                "Effect": "Allow",
                "Principal": {"Service": "lambda.amazonaws.com"},
            }
        ],
    }
)

lambda_role = aws.iam.Role(
    "qr-lambda-role",
    assume_role_policy=assume_role_policy,
)

aws.iam.RolePolicyAttachment(
    "qr-lambda-basic-execution",
    role=lambda_role.name,
    policy_arn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole",
)

# ---------------------------------------------------------------------------
# Lambda Function
# ---------------------------------------------------------------------------

lambda_function = aws.lambda_.Function(
    "qr-lambda",
    role=lambda_role.arn,
    runtime="python3.12",
    handler="app.lambda_handler",
    timeout=30,
    memory_size=256,
    code=pulumi.FileArchive(PACKAGE_DIR),
    source_code_hash=package_hash,
    environment=aws.lambda_.FunctionEnvironmentArgs(
        variables={
            # Empty — the app falls back to in-memory stats when Redis is absent.
            "REDIS_URL": "",
        },
    ),
)

# ---------------------------------------------------------------------------
# Function URL (public HTTP endpoint, no auth)
# ---------------------------------------------------------------------------

function_url = aws.lambda_.FunctionUrl(
    "qr-lambda-url",
    function_name=lambda_function.name,
    authorization_type="NONE",
)

# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------

pulumi.export("function_url", function_url.function_url)
pulumi.export("function_name", lambda_function.name)
