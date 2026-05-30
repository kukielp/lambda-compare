const TOTAL_RECORDS = 50000;
let MEMORY_MB = 1024;
const PRICE_PER_GB_SECOND = 0.0000166667;

const results = {};
let ws = null;
let currentResolve = null;

function connectWebSocket() {
    return new Promise((resolve, reject) => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            resolve(ws);
            return;
        }

        ws = new WebSocket(CONFIG.wsUrl);

        ws.onopen = () => {
            console.log("WebSocket connected");
            resolve(ws);
        };

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                handleMessage(data);
            } catch (e) {
                console.warn("Failed to parse WS message:", event.data);
            }
        };

        ws.onerror = (err) => {
            console.error("WebSocket error:", err);
            reject(err);
        };

        ws.onclose = () => {
            console.log("WebSocket closed");
            ws = null;
        };
    });
}

let currentRuntime = null;
let currentFormat = null;

function handleMessage(data) {
    // Handle configure messages
    if (data.status === "configuring" || data.status === "configured" || data.status === "configure_error") {
        handleConfigureMessage(data);
        if ((data.status === "configured" || data.status === "configure_error") && currentResolve) {
            currentResolve(data);
            currentResolve = null;
        }
        return;
    }

    // Handle verify messages
    if (data.status === "verify_started" || data.status === "verify_counts" || data.status === "verify_complete") {
        handleVerifyMessage(data);
        if (data.status === "verify_complete" && currentResolve) {
            currentResolve(data);
            currentResolve = null;
        }
        return;
    }

    if (!currentRuntime || !currentFormat) return;

    updateProgress(currentRuntime, currentFormat, data);

    if (data.status === "complete" || data.status === "warm" || data.status === "error") {
        if (currentResolve) {
            currentResolve(data);
            currentResolve = null;
        }
    }
}

function handleVerifyMessage(data) {
    const section = document.getElementById("verify-section");
    const result = document.getElementById("verify-result");
    section.style.display = "block";

    if (data.status === "verify_started") {
        result.innerHTML = '<span style="color:#71767b;">Verifying tables...</span>';
    } else if (data.status === "verify_counts") {
        result.innerHTML = `<span style="color:#71767b;">Counting... Rust: ${data.rust_count.toLocaleString()}, Python: ${data.python_count.toLocaleString()}</span>`;
    } else if (data.status === "verify_complete") {
        if (data.all_match && data.counts_match) {
            result.innerHTML = `<span class="verify-pass">PASS — Both tables have ${data.rust_count.toLocaleString()} records, ${data.records_checked} spot-checked, 0 mismatches</span>`;
        } else {
            let msg = "";
            if (!data.counts_match) {
                msg += `Count mismatch: Rust=${data.rust_count}, Python=${data.python_count}. `;
            }
            if (!data.all_match) {
                msg += `${data.mismatches} record mismatches found in ${data.records_checked} checked.`;
            }
            result.innerHTML = `<span class="verify-fail">FAIL — ${msg}</span>`;
        }
    }
}

function getFileKey(format) {
    return format === "csv" ? "registrations.csv" : "registrations.json";
}

function resetPanel(runtime, format) {
    const bar = document.getElementById(`${runtime}-${format}-bar`);
    const stats = document.getElementById(`${runtime}-${format}-stats`);
    const log = document.getElementById(`${runtime}-${format}-log`);
    bar.style.width = "0%";
    bar.textContent = "";
    stats.textContent = "Running...";
    stats.className = "stats active";
    log.innerHTML = "";
}

function updateProgress(runtime, format, data) {
    const bar = document.getElementById(`${runtime}-${format}-bar`);
    const stats = document.getElementById(`${runtime}-${format}-stats`);
    const log = document.getElementById(`${runtime}-${format}-log`);

    if (data.status === "progress") {
        const pct = Math.round((data.records_processed / TOTAL_RECORDS) * 100);
        bar.style.width = `${pct}%`;
        bar.textContent = `${pct}%`;
        stats.textContent = `${data.records_processed.toLocaleString()} / ${TOTAL_RECORDS.toLocaleString()} records — ${formatMs(data.elapsed_ms)} elapsed`;

        const entry = document.createElement("div");
        entry.className = "entry";
        entry.textContent = `${data.records_processed} records in ${formatMs(data.elapsed_ms)} (batch: ${formatMs(data.batch_time_ms)})`;
        log.appendChild(entry);
        log.scrollTop = log.scrollHeight;
    } else if (data.status === "complete") {
        bar.style.width = "100%";
        bar.textContent = "100%";
        stats.textContent = `Done! ${data.total_records.toLocaleString()} records in ${formatMs(data.total_elapsed_ms)}`;

        data.memory_mb = MEMORY_MB;
        results[`${runtime}-${format}`] = data;
        checkAllDone();
    } else if (data.status === "downloaded") {
        const entry = document.createElement("div");
        entry.className = "entry";
        entry.textContent = `Downloaded ${(data.file_size_bytes / 1024 / 1024).toFixed(1)} MB in ${formatMs(data.download_ms)}`;
        log.appendChild(entry);
    } else if (data.status === "parsed") {
        const entry = document.createElement("div");
        entry.className = "entry";
        entry.textContent = `Parsed ${data.record_count.toLocaleString()} records in ${formatMs(data.parse_ms)}`;
        log.appendChild(entry);
    } else if (data.status === "started") {
        const entry = document.createElement("div");
        entry.className = "entry";
        entry.textContent = `Started processing ${data.file_key}`;
        log.appendChild(entry);
    } else if (data.status === "error") {
        stats.textContent = `Error: ${data.message || "unknown"}`;
        stats.style.color = "#ef4444";
    }
}

function formatMs(ms) {
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(2)}s`;
}

function estimateCost(durationMs, memMb) {
    const mem = memMb || MEMORY_MB;
    const gbSeconds = (mem / 1024) * (durationMs / 1000);
    const computeCost = gbSeconds * PRICE_PER_GB_SECOND;
    const requestCost = 0.0000002;
    return computeCost + requestCost;
}

async function sendAndWait(action, body) {
    await connectWebSocket();
    return new Promise((resolve) => {
        currentResolve = resolve;
        ws.send(JSON.stringify({ action, ...body }));
    });
}

async function runTest(runtime, format) {
    setButtonsDisabled(true);
    currentRuntime = runtime;
    currentFormat = format;
    resetPanel(runtime, format);

    const action = runtime === "rust" ? "run_rust" : "run_python";
    const fileKey = getFileKey(format);

    try {
        await sendAndWait(action, { file_key: fileKey });
    } catch (e) {
        updateProgress(runtime, format, { status: "error", message: e.message });
    }

    currentRuntime = null;
    currentFormat = null;
    setButtonsDisabled(false);
}

async function warmUp() {
    const btn = document.getElementById("btn-warmup");
    btn.textContent = "Warming up...";
    btn.disabled = true;

    try {
        await connectWebSocket();

        currentRuntime = "rust";
        currentFormat = "csv";
        await sendAndWait("run_rust", { warmup: true });

        currentRuntime = "python";
        currentFormat = "csv";
        await sendAndWait("run_python", { warmup: true });

        btn.textContent = "Warmed Up!";
    } catch (e) {
        btn.textContent = "Warm Up Failed";
        console.error(e);
    }

    currentRuntime = null;
    currentFormat = null;

    setTimeout(() => {
        btn.textContent = "Warm Up";
        btn.disabled = false;
    }, 2000);
}

async function runAll() {
    setButtonsDisabled(true);
    const btn = document.getElementById("btn-run-all");
    btn.textContent = "Running...";

    try {
        await connectWebSocket();

        // Warm up
        currentRuntime = "rust";
        currentFormat = "csv";
        await sendAndWait("run_rust", { warmup: true });
        currentRuntime = "python";
        currentFormat = "csv";
        await sendAndWait("run_python", { warmup: true });

        await new Promise(r => setTimeout(r, 1000));

        // Run all 4 tests sequentially
        currentRuntime = "rust";
        currentFormat = "csv";
        resetPanel("rust", "csv");
        await sendAndWait("run_rust", { file_key: "registrations.csv" });

        currentRuntime = "rust";
        currentFormat = "json";
        resetPanel("rust", "json");
        await sendAndWait("run_rust", { file_key: "registrations.json" });

        currentRuntime = "python";
        currentFormat = "csv";
        resetPanel("python", "csv");
        await sendAndWait("run_python", { file_key: "registrations.csv" });

        currentRuntime = "python";
        currentFormat = "json";
        resetPanel("python", "json");
        await sendAndWait("run_python", { file_key: "registrations.json" });
    } catch (e) {
        console.error("Run all failed:", e);
    }

    currentRuntime = null;
    currentFormat = null;
    btn.textContent = "Run All Tests";
    setButtonsDisabled(false);
}

function setButtonsDisabled(disabled) {
    document.querySelectorAll("button").forEach(b => b.disabled = disabled);
}

function handleConfigureMessage(data) {
    const status = document.getElementById("mem-status");
    if (data.status === "configuring") {
        status.textContent = "Updating...";
        status.style.color = "#f59e0b";
    } else if (data.status === "configured") {
        status.textContent = `Set to ${data.memory_size} MB (${data.vcpu} vCPU)`;
        status.style.color = "#22c55e";
        MEMORY_MB = data.memory_size;
    } else if (data.status === "configure_error") {
        status.textContent = `Error: ${data.message}`;
        status.style.color = "#ef4444";
    }
}

async function setMemory(size) {
    // Update active button
    document.querySelectorAll(".mem-btn").forEach(btn => {
        btn.classList.toggle("active", parseInt(btn.textContent) === size);
    });

    const status = document.getElementById("mem-status");

    // 1024 is the default deployed size — skip API call if already set
    if (size === MEMORY_MB) {
        status.textContent = `Already at ${size} MB`;
        status.style.color = "#71767b";
        return;
    }

    setButtonsDisabled(true);
    status.textContent = "Configuring...";
    status.style.color = "#f59e0b";

    try {
        await sendAndWait("configure", { memory_size: size });
    } catch (e) {
        status.textContent = `Error: ${e.message}`;
        status.style.color = "#ef4444";
    }

    setButtonsDisabled(false);
}

async function verify() {
    const btn = document.getElementById("btn-verify");
    btn.textContent = "Verifying...";
    btn.disabled = true;

    try {
        await sendAndWait("verify", {});
    } catch (e) {
        const result = document.getElementById("verify-result");
        const section = document.getElementById("verify-section");
        section.style.display = "block";
        result.innerHTML = `<span class="verify-fail">Error: ${e.message}</span>`;
    }

    btn.textContent = "Verify Data";
    btn.disabled = false;
}

const SOURCE_CODE = {
    rust: `use aws_sdk_apigatewaymanagement::primitives::Blob;
use aws_sdk_dynamodb::types::{AttributeValue, PutRequest, WriteRequest};
use lambda_runtime::{service_fn, Error, LambdaEvent};
use serde::{Deserialize, Serialize};
use std::env;
use std::io::Cursor;
use std::time::Instant;

#[derive(Debug, Clone, Deserialize, Serialize)]
struct Registration {
    registration_id: String,
    event_id: String,
    event_name: String,
    attendee_name: String,
    email: String,
    phone: String,
    ticket_type: String,
    purchase_date: String,
    amount_paid: String,
    payment_method: String,
    seat_section: String,
}

#[derive(Debug, Deserialize)]
struct WebSocketEvent {
    #[serde(rename = "requestContext")]
    request_context: RequestContext,
    body: Option<String>,
}

#[derive(Debug, Deserialize)]
struct RequestContext {
    #[serde(rename = "connectionId")]
    connection_id: String,
}

#[derive(Debug, Deserialize)]
struct RequestBody {
    file_key: Option<String>,
    warmup: Option<bool>,
}

async fn send_ws_message(
    apigw_client: &aws_sdk_apigatewaymanagement::Client,
    connection_id: &str,
    data: &serde_json::Value,
) {
    let payload = serde_json::to_vec(data).unwrap_or_default();
    let _ = apigw_client
        .post_to_connection()
        .connection_id(connection_id)
        .data(Blob::new(payload))
        .send()
        .await;
}

#[tokio::main]
async fn main() -> Result<(), Error> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .without_time()
        .init();

    lambda_runtime::run(service_fn(handler)).await
}

async fn handler(event: LambdaEvent<serde_json::Value>) -> Result<serde_json::Value, Error> {
    let ws_event: WebSocketEvent = serde_json::from_value(event.payload)?;
    let connection_id = ws_event.request_context.connection_id;
    let body_str = ws_event.body.unwrap_or_else(|| "{}".to_string());
    let request_body: RequestBody = serde_json::from_str(&body_str).unwrap_or(RequestBody {
        file_key: None,
        warmup: None,
    });

    let websocket_url = env::var("WEBSOCKET_URL")?;
    let config = aws_config::load_defaults(aws_config::BehaviorVersion::latest()).await;
    let apigw_config = aws_sdk_apigatewaymanagement::config::Builder::from(&config)
        .endpoint_url(&websocket_url)
        .build();
    let apigw_client = aws_sdk_apigatewaymanagement::Client::from_conf(apigw_config);

    if request_body.warmup.unwrap_or(false) {
        send_ws_message(&apigw_client, &connection_id, &serde_json::json!({"status": "warm"})).await;
        return Ok(serde_json::json!({"statusCode": 200}));
    }

    let file_key = request_body.file_key.unwrap_or_default();

    if let Err(e) = process_file(&apigw_client, &connection_id, &file_key).await {
        send_ws_message(
            &apigw_client,
            &connection_id,
            &serde_json::json!({"status": "error", "message": e.to_string()}),
        )
        .await;
    }

    Ok(serde_json::json!({"statusCode": 200}))
}

async fn process_file(
    apigw_client: &aws_sdk_apigatewaymanagement::Client,
    connection_id: &str,
    file_key: &str,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let bucket_name = env::var("BUCKET_NAME")?;
    let table_name = env::var("TABLE_NAME")?;

    let config = aws_config::load_defaults(aws_config::BehaviorVersion::latest()).await;
    let s3_client = aws_sdk_s3::Client::new(&config);
    let dynamo_client = aws_sdk_dynamodb::Client::new(&config);

    let start = Instant::now();

    send_ws_message(apigw_client, connection_id, &serde_json::json!({
        "status": "started",
        "file_key": file_key,
        "runtime": "rust"
    }))
    .await;

    let resp = s3_client
        .get_object()
        .bucket(&bucket_name)
        .key(file_key)
        .send()
        .await?;

    let body_bytes = resp.body.collect().await?.into_bytes();
    let download_ms = start.elapsed().as_millis() as u64;
    let file_size = body_bytes.len() as u64;

    send_ws_message(apigw_client, connection_id, &serde_json::json!({
        "status": "downloaded",
        "download_ms": download_ms,
        "file_size_bytes": file_size
    }))
    .await;

    let parse_start = Instant::now();
    let records: Vec<Registration> = if file_key.ends_with(".csv") {
        let cursor = Cursor::new(&body_bytes);
        let mut rdr = csv::Reader::from_reader(cursor);
        rdr.deserialize().collect::<Result<Vec<_>, _>>()?
    } else {
        serde_json::from_slice(&body_bytes)?
    };
    let parse_ms = parse_start.elapsed().as_millis() as u64;

    send_ws_message(apigw_client, connection_id, &serde_json::json!({
        "status": "parsed",
        "parse_ms": parse_ms,
        "record_count": records.len()
    }))
    .await;

    let mut processed: u64 = 0;
    let mut batch_start = Instant::now();

    for chunk in records.chunks(25) {
        write_batch(&dynamo_client, &table_name, chunk).await?;
        processed += chunk.len() as u64;

        if processed % 1000 == 0 {
            let elapsed = start.elapsed().as_millis() as u64;
            let batch_time = batch_start.elapsed().as_millis() as u64;

            send_ws_message(apigw_client, connection_id, &serde_json::json!({
                "status": "progress",
                "records_processed": processed,
                "elapsed_ms": elapsed,
                "batch_time_ms": batch_time
            }))
            .await;
            batch_start = Instant::now();
        }
    }

    let total_elapsed = start.elapsed().as_millis() as u64;
    send_ws_message(apigw_client, connection_id, &serde_json::json!({
        "status": "complete",
        "runtime": "rust",
        "file_key": file_key,
        "total_records": processed,
        "total_elapsed_ms": total_elapsed,
        "avg_per_1000_ms": if processed > 0 { total_elapsed / (processed / 1000) } else { 0 },
        "download_ms": download_ms,
        "parse_ms": parse_ms
    }))
    .await;

    Ok(())
}

async fn write_batch(
    client: &aws_sdk_dynamodb::Client,
    table_name: &str,
    items: &[Registration],
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let write_requests: Vec<WriteRequest> = items
        .iter()
        .map(|r| {
            WriteRequest::builder()
                .put_request(
                    PutRequest::builder()
                        .item("registration_id", AttributeValue::S(r.registration_id.clone()))
                        .item("event_id", AttributeValue::S(r.event_id.clone()))
                        .item("event_name", AttributeValue::S(r.event_name.clone()))
                        .item("attendee_name", AttributeValue::S(r.attendee_name.clone()))
                        .item("email", AttributeValue::S(r.email.clone()))
                        .item("phone", AttributeValue::S(r.phone.clone()))
                        .item("ticket_type", AttributeValue::S(r.ticket_type.clone()))
                        .item("purchase_date", AttributeValue::S(r.purchase_date.clone()))
                        .item("amount_paid", AttributeValue::N(r.amount_paid.clone()))
                        .item("payment_method", AttributeValue::S(r.payment_method.clone()))
                        .item("seat_section", AttributeValue::S(r.seat_section.clone()))
                        .build()
                        .expect("valid put request"),
                )
                .build()
        })
        .collect();

    let mut unprocessed = write_requests;
    loop {
        let resp = client
            .batch_write_item()
            .request_items(table_name, unprocessed)
            .send()
            .await?;

        match resp.unprocessed_items() {
            Some(items) if items.contains_key(table_name) => {
                unprocessed = items.get(table_name).unwrap().clone();
                tokio::time::sleep(std::time::Duration::from_millis(50)).await;
            }
            _ => break,
        }
    }

    Ok(())
}`,
    python: `import csv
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

    return {"statusCode": 200}`,
};

function toggleCode(runtime) {
    const panel = document.getElementById(`${runtime}-code`);
    const btn = panel.previousElementSibling;

    if (panel.style.display === "none") {
        const code = SOURCE_CODE[runtime];
        const lines = code.split("\n");
        const numbered = lines.map((line, i) =>
            `<span class="line-number">${i + 1}</span>${escapeHtml(line)}`
        ).join("\n");
        panel.innerHTML = `<pre>${numbered}</pre>`;
        panel.style.display = "block";
        btn.textContent = "Hide Code";
    } else {
        panel.style.display = "none";
        btn.textContent = "Show Code";
    }
}

function escapeHtml(str) {
    return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function checkAllDone() {
    const tests = ["rust-csv", "rust-json", "python-csv", "python-json"];
    const allDone = tests.every(t => results[t]);
    if (!allDone) return;

    const section = document.getElementById("results-section");
    section.style.display = "block";

    const tbody = document.getElementById("results-body");
    tbody.innerHTML = "";

    for (const test of tests) {
        const data = results[test];
        const [runtime, format] = test.split("-");
        const memUsed = data.memory_mb || MEMORY_MB;
        const cost = estimateCost(data.total_elapsed_ms, memUsed);

        const row = document.createElement("tr");
        row.className = `${runtime}-row`;
        row.innerHTML = `
            <td>${runtime.charAt(0).toUpperCase() + runtime.slice(1)} + ${format.toUpperCase()}</td>
            <td>${memUsed} MB</td>
            <td>${formatMs(data.total_elapsed_ms)}</td>
            <td>${formatMs(data.avg_per_1000_ms)}</td>
            <td>${formatMs(data.download_ms)}</td>
            <td>${formatMs(data.parse_ms)}</td>
            <td>$${cost.toFixed(7)}</td>
        `;
        tbody.appendChild(row);
    }

    // Calculate savings
    const pythonAvgMs = (results["python-csv"].total_elapsed_ms + results["python-json"].total_elapsed_ms) / 2;
    const rustAvgMs = (results["rust-csv"].total_elapsed_ms + results["rust-json"].total_elapsed_ms) / 2;
    const speedup = (pythonAvgMs / rustAvgMs).toFixed(1);
    const memUsed = results["rust-csv"].memory_mb || MEMORY_MB;
    const pythonCost = estimateCost(pythonAvgMs, memUsed);
    const rustCost = estimateCost(rustAvgMs, memUsed);
    const savingsPct = ((1 - rustCost / pythonCost) * 100).toFixed(0);

    // Project to 1M events/day
    const invocationsPerDay = 1000000 / 50000;
    const dailyPythonCost = pythonCost * invocationsPerDay * 30;
    const dailyRustCost = rustCost * invocationsPerDay * 30;
    const monthlySavings = (dailyPythonCost - dailyRustCost).toFixed(2);

    const summary = document.getElementById("savings-summary");
    summary.innerHTML = `
        <strong>Rust is ${speedup}x faster</strong> — saving ${savingsPct}% on compute costs.<br>
        At 1M events/day, that's <strong>$${monthlySavings}/month saved</strong> on this workload alone.
    `;
}
