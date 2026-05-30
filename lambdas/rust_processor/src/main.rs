use aws_sdk_apigatewaymanagement::primitives::Blob;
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
}
