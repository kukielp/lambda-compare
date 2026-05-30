import csv
import io
import json
import os
import time
from decimal import Decimal

import boto3

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

BUCKET_NAME = os.environ["BUCKET_NAME"]
TABLE_NAME = os.environ["TABLE_NAME"]
WEBSOCKET_URL = os.environ["WEBSOCKET_URL"]


def send_message(connection_id, data):
    """Post a message back to the WebSocket client."""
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

    if body.get("warmup"):
        send_message(connection_id, {"status": "warm"})
        return {"statusCode": 200}

    file_key = body["file_key"]
    table = dynamodb.Table(TABLE_NAME)

    start_time = time.time()

    send_message(connection_id, {
        "status": "started",
        "file_key": file_key,
        "runtime": "python",
    })

    obj = s3.get_object(Bucket=BUCKET_NAME, Key=file_key)
    raw = obj["Body"].read().decode("utf-8")

    download_time = (time.time() - start_time) * 1000
    send_message(connection_id, {
        "status": "downloaded",
        "download_ms": round(download_time),
        "file_size_bytes": len(raw),
    })

    parse_start = time.time()
    if file_key.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(raw))
        records = list(reader)
    else:
        records = json.loads(raw)
    parse_time = (time.time() - parse_start) * 1000

    send_message(connection_id, {
        "status": "parsed",
        "parse_ms": round(parse_time),
        "record_count": len(records),
    })

    processed = 0
    batch_start = time.time()

    with table.batch_writer() as batch:
        for record in records:
            record["amount_paid"] = Decimal(str(record["amount_paid"]))
            batch.put_item(Item=record)
            processed += 1

            if processed % 1000 == 0:
                now = time.time()
                elapsed = (now - start_time) * 1000
                batch_time = (now - batch_start) * 1000
                send_message(connection_id, {
                    "status": "progress",
                    "records_processed": processed,
                    "elapsed_ms": round(elapsed),
                    "batch_time_ms": round(batch_time),
                })
                batch_start = time.time()

    total_elapsed = (time.time() - start_time) * 1000
    send_message(connection_id, {
        "status": "complete",
        "runtime": "python",
        "file_key": file_key,
        "total_records": processed,
        "total_elapsed_ms": round(total_elapsed),
        "avg_per_1000_ms": round(total_elapsed / (processed / 1000)) if processed > 0 else 0,
        "download_ms": round(download_time),
        "parse_ms": round(parse_time),
    })

    return {"statusCode": 200}
