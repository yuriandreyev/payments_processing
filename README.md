# Payments processing

## Run the stack with Docker Compose

Set `API_KEY` in your environment or project `.env`, then run:

```sh
docker compose up --build -d
docker compose logs -f api publisher consumer
```

The API listens on `127.0.0.1:8000` (override with `API_PORT`). A one-shot `migrate` service applies Alembic migrations before either application starts. The publisher and consumer also wait for RabbitMQ. All three applications use Compose service names and internal ports. Use `docker compose down` to stop the stack while keeping its volumes.


## Local PostgreSQL

Start PostgreSQL with `make db-up`. The command waits for the database to accept connections. Stop it with `make db-down`. The Compose volume retains data between runs.

Use this SQLAlchemy async connection URL for a locally running API or tests.

```text
postgresql+asyncpg://payments:local-postgres-placeholder@127.0.0.1:5432/payments
```

Compose uses these defaults automatically. To customize them, copy `.env.example` to `.env` and update the connection URL to match. PostgreSQL initializes the database and credentials when the volume is first created.

Apply the payments migration after starting PostgreSQL.

```sh
DATABASE_URL='postgresql+asyncpg://payments:local-postgres-placeholder@127.0.0.1:5432/payments' make migrate
```

For a test database with its own volume and host port, use a separate Compose project.

```sh
COMPOSE_PROJECT_NAME=payments-test POSTGRES_PORT=5433 make db-up
export TEST_DATABASE_URL='postgresql+asyncpg://payments:local-postgres-placeholder@127.0.0.1:5433/payments'
DATABASE_URL="$TEST_DATABASE_URL" make migrate
make verify
COMPOSE_PROJECT_NAME=payments-test make db-down
```

The PostgreSQL integration test runs when `TEST_DATABASE_URL` is set.

All API requests, including requests without a body, require a valid `X-API-Key` and `Content-Type: application/json`. Invalid credentials return HTTP 401. Authenticated requests with a missing or unsupported content type return HTTP 415.

## Create a payment

Send fractional amounts as decimal strings, for example `"125.50"`. Amounts must be positive, fit `NUMERIC(18, 2)`, and represent an exact number of cents.

Set `API_KEY` and `DATABASE_URL` in the server environment, apply the migration with `make migrate`, then start the API with `make run-api`. Interactive documentation and the OpenAPI schema are disabled.

```sh
curl -i http://127.0.0.1:8000/api/v1/payments \
  -H "X-API-Key: $API_KEY" \
  -H 'Idempotency-Key: order-123-payment' \
  -H 'Content-Type: application/json' \
  -d '{"amount":"125.50","currency":"RUB","description":"Demo payment","metadata":{"order_id":"123"},"webhook_url":"http://webhook-receiver:8080/webhook"}'
```

A successful request returns HTTP 202 with `payment_id`, `status`, and `created_at`. A matching retry returns the stored payment. Reusing a key with different request fields returns HTTP 409. Each new payment commits together with one `payments.new` outbox event. Idempotency keys accept up to 255 characters and must contain a non-whitespace character. Use a webhook URL reachable from the consumer container.

## Get a payment

Send `GET /api/v1/payments/{payment_id}` with `X-API-Key` and `Content-Type: application/json`. The response includes the payment details and timestamps. Amounts in payment responses and webhook payloads use decimal strings with two fractional digits, for example `"125.50"`. Unknown payment IDs return HTTP 404 and malformed UUIDs return HTTP 422.

## Run the outbox publisher

Start the development services with `make infra-up`. Set `DATABASE_URL` to the migrated payments database and `RABBITMQ_URL` to the broker URL (the default Compose credentials use `amqp://payments:local-rabbitmq-placeholder@127.0.0.1:5672/`). Run `make migrate`, then `make run-worker` to start the polling loop in the worker process.

The worker publishes persistent JSON payloads to the durable direct exchange `payments` with routing key `payments.new`. The durable queue has the same name as the routing key. Each AMQP message carries the outbox UUID as its `message_id`. Delivery is at least once: if the database transaction fails after confirmation, the next attempt reuses that ID.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `OUTBOX_BATCH_SIZE` | 5 | Rows locked per transaction, from 1 to 32 |
| `OUTBOX_PUBLISH_TIMEOUT` | 5 | Broker I/O timeout in seconds per publish |
| `OUTBOX_POLL_INTERVAL` | 1 | Seconds between empty polls |
| `OUTBOX_RETRY_INTERVAL` | 3 | Seconds before reconnecting after failure |

For publisher integration tests, point `TEST_DATABASE_URL` at the test database and `TEST_RABBITMQ_URL` at a dedicated test broker or virtual host with an empty `payments.new` queue.

## Consume payment events

Compose starts one FastStream consumer. To run it locally with the same database and broker settings as the publisher, run `PYTHONPATH=src uv run python -m event_processor.consumer`.

The handler reads `payments.new` from the `payments` exchange. It expects AMQP type `payments.new`, a UUID message ID, content type `application/json`, and a JSON object containing a UUID `payment_id`. It locks the payment row, checks its current status, and charges only a pending payment. The simulated gateway waits 2–5 seconds and returns success with 90% probability or decline with 10% probability. Both outcomes commit a terminal status and processing timestamp. A crash before commit leaves the payment pending and permits another simulated charge. A real gateway would need provider-side idempotency for that case.

After commit, the handler locks the row in a second transaction. If the webhook is still due, it posts `payment_id`, `status`, `amount`, `currency`, and `processed_at` to the registered URL and records `webhook_sent_at` on a 2xx response. Redelivery resumes from the committed state. A receiver can see the same notification again if it accepts a request and the consumer crashes before recording delivery.

Each delivery gets up to three attempts with waits of one and two seconds. This includes malformed envelopes, unknown payment IDs, and webhook failures. After the third failure the consumer publishes the original body to the durable `payments.new.dlq` queue as a persistent message. It acknowledges the source delivery after RabbitMQ confirms the dead-letter copy. If that transfer fails, the broker requeues the source delivery. A process crash can restart the attempt count.
