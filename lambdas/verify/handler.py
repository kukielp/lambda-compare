import json
import os
import random

import boto3

WEBSOCKET_URL = os.environ["WEBSOCKET_URL"]
RUST_TABLE = os.environ["RUST_TABLE"]
PYTHON_TABLE = os.environ["PYTHON_TABLE"]


def send_message(connection_id, data):
    apigw = boto3.client(
        "apigatewaymanagementapi",
        endpoint_url=WEBSOCKET_URL,
    )
    apigw.post_to_connection(
        ConnectionId=connection_id,
        Data=json.dumps(data).encode(),
    )


def full_count(dynamo, table_name):
    count = 0
    params = {"TableName": table_name, "Select": "COUNT"}
    while True:
        resp = dynamo.scan(**params)
        count += resp["Count"]
        if "LastEvaluatedKey" not in resp:
            break
        params["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return count


def get_sample_ids(dynamo, table_name, limit=100):
    resp = dynamo.scan(
        TableName=table_name,
        Limit=limit,
        ProjectionExpression="registration_id",
    )
    return [item["registration_id"]["S"] for item in resp["Items"]]


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    dynamo = boto3.client("dynamodb")

    send_message(connection_id, {"status": "verify_started"})

    rust_count = full_count(dynamo, RUST_TABLE)
    python_count = full_count(dynamo, PYTHON_TABLE)

    send_message(connection_id, {
        "status": "verify_counts",
        "rust_count": rust_count,
        "python_count": python_count,
        "counts_match": rust_count == python_count,
    })

    # Spot check 20 random records
    sample_ids = get_sample_ids(dynamo, RUST_TABLE, limit=200)
    random.seed(42)
    check_ids = random.sample(sample_ids, min(20, len(sample_ids)))

    mismatches = 0
    mismatch_details = []
    for rid in check_ids:
        key = {"registration_id": {"S": rid}}
        rust_item = dynamo.get_item(TableName=RUST_TABLE, Key=key).get("Item")
        python_item = dynamo.get_item(TableName=PYTHON_TABLE, Key=key).get("Item")

        if rust_item != python_item:
            mismatches += 1
            mismatch_details.append({
                "registration_id": rid,
                "rust_exists": rust_item is not None,
                "python_exists": python_item is not None,
            })

    send_message(connection_id, {
        "status": "verify_complete",
        "rust_count": rust_count,
        "python_count": python_count,
        "counts_match": rust_count == python_count,
        "records_checked": len(check_ids),
        "mismatches": mismatches,
        "all_match": mismatches == 0,
        "mismatch_details": mismatch_details,
    })

    return {"statusCode": 200}
