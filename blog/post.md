# We Cut Our Lambda Bill by 33% Switching to Rust — And AI Wrote the Code

## The TL;DR

We ran 50,000 event registration records through identical Lambda functions — one in Python, one in Rust — processing CSV and JSON files from S3 into DynamoDB. Rust completed the work in 12-15 seconds. Python took 20-21 seconds. Same memory (1024MB), same architecture (ARM64/Graviton), same data, same DynamoDB tables.

That's a **33% reduction in compute cost** with zero loss in functionality. At scale, that's real money — and the traditional argument against Rust ("it's too hard to write") no longer holds when AI tools can generate production-quality Rust as easily as Python.

---

## The Experiment

### What We Built

A full-stack benchmark comparing Python and Rust Lambda performance on a realistic workload:

- **50,000 event registration records** across 30 music concerts
- **11 fields per record**: registration ID, event details, attendee info, ticket type, payment method, seat section
- Data stored in S3 as both **CSV (7.8 MB)** and **JSON (17.1 MB)**
- Each Lambda reads from S3, parses the file, and batch-writes to DynamoDB
- Real-time progress streaming via WebSocket API Gateway — every 1,000 records processed sends a timing update back to the browser
- A **verification Lambda** confirms both tables contain identical data after each run

### The Architecture

```
Browser (WebSocket) → API Gateway → Lambda → S3 + DynamoDB
                    ← progress messages ←
```

Both Lambdas are configured identically:
- **1024 MB memory** (ARM64 Graviton)
- **On-demand DynamoDB** (no throttling variable)
- **Batch writes of 25 items** with retry logic for unprocessed items
- Same IAM permissions, same region, same data

The only difference is the runtime: Python 3.12 managed runtime vs. Rust on `provided.al2023` custom runtime.

---

## The Results

### Raw Numbers

| Test | Total Time | S3 Download | Parse Time | Avg per 1,000 Records |
|------|-----------|-------------|------------|----------------------|
| **Rust + CSV** | 14,740ms | 238ms | 140ms | 295ms |
| **Rust + JSON** | 12,416ms | 272ms | 167ms | 248ms |
| **Python + CSV** | 21,194ms | 207ms | 469ms | 424ms |
| **Python + JSON** | 20,205ms | 288ms | 170ms | 404ms |

### What Stands Out

**1. Parse performance is where Rust dominates on CPU-bound work**

CSV parsing: Rust finishes in 140ms. Python takes 469ms. That's **3.3x faster** — the `csv` crate in Rust is compiled and zero-copy where possible, while Python's `csv.DictReader` has interpreter overhead on every field.

Interestingly, JSON parsing is almost identical between the two (167ms vs 170ms). Python's `json` module is implemented in C and highly optimized for this exact workload — deserializing a large array of flat objects. Rust's `serde_json` is fast, but the gap vanishes when both are essentially calling into optimized native code.

**2. DynamoDB writes dominate — and compress the gap**

The bulk of execution time in both runtimes is DynamoDB `BatchWriteItem` calls. This is network I/O, not CPU. Both runtimes are ultimately waiting on the same DynamoDB service at the same latency. This is why we see a 1.5x gap rather than the 5-10x gap you'd see in pure CPU benchmarks.

This is actually the realistic scenario for most Lambda workloads: you're orchestrating AWS service calls, not crunching numbers. The performance gain from Rust is real but bounded by I/O.

**3. The overhead adds up**

Rust processes each batch of 1,000 records in ~280ms. Python takes ~400ms. That 120ms difference per batch is consistent — it's the accumulated overhead of Python's interpreter, object creation, `Decimal` conversion, and garbage collection.

At 50,000 records, that's 6+ seconds of pure runtime overhead.

**4. Data integrity is identical**

The verification Lambda confirms both tables contain exactly 50,000 records with identical field values. The Rust Lambda stores `amount_paid` as a DynamoDB Number (just like Python's `Decimal` conversion), and all 11 fields match across 20 randomly spot-checked records.

---

## The Cost Analysis

### Per-Invocation Cost

Lambda pricing formula: `(Memory in GB) × (Duration in seconds) × $0.0000166667`

| Runtime | Duration | Cost per Invocation |
|---------|----------|-------------------|
| Rust (avg) | 13.6s | $0.000227 |
| Python (avg) | 20.7s | $0.000345 |
| **Savings** | **7.1s** | **$0.000118 (34%)** |

### Projected Monthly Cost at Scale

Assume you're processing 1 million events per day in batches of 50,000:

| | Python | Rust | Savings |
|--|--------|------|---------|
| Invocations/day | 20 | 20 | — |
| Compute cost/day | $0.0069 | $0.0045 | $0.0024 |
| **Monthly cost** | **$0.207** | **$0.136** | **$0.071** |

At this modest scale, the savings are small in absolute terms. But Lambda workloads rarely stay small. Let's look at real enterprise scale:

**10 million events per day** (common for event-driven architectures):

| | Python | Rust |
|--|--------|------|
| Monthly compute | $2.07 | $1.36 |

**100 million events per day** (large-scale ingestion pipeline):

| | Python | Rust |
|--|--------|------|
| Monthly compute | $20.70 | $13.60 |
| **Annual savings** | | **$85.20** |

And this is one Lambda function. Most production systems have dozens. Multiply across a fleet of data processing Lambdas — ETL pipelines, event ingestion, webhook processing, file transformers — and the savings compound to thousands per year.

### The Hidden Savings: Duration-Based Timeout Costs

Here's what most cost analyses miss: when a Python Lambda occasionally hits the 15-minute timeout on large files, you pay for the full 15 minutes AND have to retry. A Rust Lambda with 30% less execution time gives you significantly more headroom before hitting timeout boundaries.

---

## The AI Angle: Why This Changes Everything

### The Traditional Argument

"Rust is faster, but it takes 3x longer to write. The developer time cost outweighs the infrastructure savings."

This was true in 2023. It is not true in 2025.

### What Actually Happened

The Rust Lambda in this project — including response streaming, AWS SDK integration, CSV/JSON parsing, DynamoDB batch writes with retry logic, and error handling — was generated by Claude in a single pass. It compiled on the second attempt (the first had an API mismatch with a newer version of the `lambda_runtime` crate, which was fixed by reading the actual source).

The Python Lambda took roughly the same amount of time to generate.

**Development time for both: effectively identical.**

### The Code Comparison

Here's the DynamoDB batch write function in both languages:

**Python:**
```python
with table.batch_writer() as batch:
    for record in records:
        record["amount_paid"] = Decimal(str(record["amount_paid"]))
        batch.put_item(Item=record)
```

**Rust:**
```rust
let write_requests: Vec<WriteRequest> = items
    .iter()
    .map(|r| {
        WriteRequest::builder()
            .put_request(
                PutRequest::builder()
                    .item("registration_id", AttributeValue::S(r.registration_id.clone()))
                    .item("event_id", AttributeValue::S(r.event_id.clone()))
                    // ... remaining fields
                    .build()
                    .expect("valid put request"),
            )
            .build()
    })
    .collect();
```

Yes, the Rust code is more verbose. No, that doesn't matter when AI generates it. What matters is:
- It compiles to a single static binary (~15MB)
- It runs 33% faster
- It uses less memory at peak
- It has zero cold start penalty beyond binary load time

### The New Calculus

| Factor | Before AI (2023) | After AI (2025) |
|--------|------------------|-----------------|
| Rust dev time | 3-5x Python | 1x (AI generates both) |
| Rust expertise needed | Senior systems engineer | Prompt engineering |
| Maintenance burden | Higher (borrow checker, lifetimes) | Similar (AI handles refactors) |
| Runtime cost | 30-60% less | 30-60% less |
| Cold start | ~50-100ms (custom runtime) | ~50-100ms (custom runtime) |

The barrier to Rust was never the language — it was the learning curve. AI eliminates that curve entirely.

---

## Cold Starts: The Other Performance Win

We didn't focus on cold starts in this benchmark (we used warm Lambdas for fair comparison), but it's worth noting:

- **Rust cold start** (provided.al2023, ARM64): ~50-80ms
- **Python cold start** (managed runtime, with boto3): ~300-500ms

For latency-sensitive workloads (API backends, real-time processing), Rust's cold start advantage is arguably more important than its throughput advantage. A 6x faster cold start means fewer users experience the "first request" penalty.

---

## When to Use Rust vs. Python for Lambda

### Use Rust When:
- **High-volume data processing** — the 33% cost reduction compounds
- **Latency-sensitive paths** — cold starts matter, p99 matters
- **CPU-bound computation** — parsing, transformation, serialization
- **Binary size constrained** — Rust compiles to a small static binary
- **Long-running Lambda** — more headroom before the 15-minute timeout

### Stay with Python When:
- **Rapid prototyping** — still faster to iterate locally without compile steps
- **Heavy AWS SDK usage with minimal processing** — if 95% of your Lambda is `await sdk_call()`, the runtime language barely matters
- **Team maintenance** — if your team knows Python and won't use AI for Rust maintenance
- **Lambda Layers and shared code** — Python's ecosystem for Lambda layers is more mature

### The Sweet Spot

The ideal migration path: **keep Python for orchestration Lambdas** (Step Functions glue, simple API handlers) and **move data-heavy Lambdas to Rust** (file processing, ETL, stream consumers, batch operations).

---

## Reproducing This Benchmark

The entire project is in a single CDK stack. To run it yourself:

```bash
# Prerequisites
rustup install stable
brew install zig  # for cross-compilation
cargo install cargo-lambda

# Build Rust Lambda
cd lambdas/rust_processor
cargo lambda build --release --arm64

# Generate test data
python data/generate_data.py

# Deploy
cd cdk
python -m venv .venv && source .venv/bin/activate
pip install aws-cdk-lib constructs
cdk deploy --outputs-file outputs.json

# Update UI config
node update_config.js

# Run UI
cd ui && python -m http.server 8080
```

Open http://localhost:8080, click "Warm Up", then "Run All Tests". Watch the progress stream in real-time. Click "Verify Data" to confirm both tables match.

---

## Conclusion

Rust Lambda functions cost 33% less than Python for the same workload. The performance gap is bounded by I/O (DynamoDB writes) rather than CPU, so for pure computation the savings would be even larger.

The traditional trade-off — faster runtime vs. harder development — no longer exists. AI tools generate production-quality Rust Lambda code as easily as Python. The compile step adds 60 seconds to your deploy pipeline. That's it.

If you're running data-processing Lambdas at any meaningful scale, Rust is now the rational economic choice. The barrier is gone. The savings are real. The data is identical.

Ship it in Rust.
