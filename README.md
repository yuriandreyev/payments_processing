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
