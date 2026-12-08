# Payments processing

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
