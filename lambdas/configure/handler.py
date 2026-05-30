import json
import os
import time

import boto3

WEBSOCKET_URL = os.environ["WEBSOCKET_URL"]

lambda_client = boto3.client("lambda")

VALID_MEMORY_SIZES = [128, 4096, 10240]
TARGET_FUNCTIONS = ["lambda-compare-rust", "lambda-compare-python"]


def send_message(connection_id, data):
    apigw = boto3.client(
        "apigatewaymanagementapi",
        endpoint_url=WEBSOCKET_URL,
    )
    apigw.post_to_connection(
        ConnectionId=connection_id,
        Data=json.dumps(data).encode(),
    )


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    body = json.loads(event.get("body", "{}"))
    memory_size = body.get("memory_size")

    if memory_size not in VALID_MEMORY_SIZES:
        send_message(connection_id, {
            "status": "configure_error",
            "message": f"Invalid memory_size. Must be one of {VALID_MEMORY_SIZES}",
        })
        return {"statusCode": 400}

    send_message(connection_id, {
        "status": "configuring",
        "memory_size": memory_size,
    })

    for fn_name in TARGET_FUNCTIONS:
        lambda_client.update_function_configuration(
            FunctionName=fn_name,
            MemorySize=memory_size,
        )

    # Wait for both functions to finish updating
    for fn_name in TARGET_FUNCTIONS:
        while True:
            resp = lambda_client.get_function_configuration(FunctionName=fn_name)
            if resp["LastUpdateStatus"] == "Successful":
                break
            time.sleep(1)

    send_message(connection_id, {
        "status": "configured",
        "memory_size": memory_size,
        "vcpu": round(memory_size / 1769, 2),
    })

    return {"statusCode": 200}
