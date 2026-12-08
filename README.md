# Payments processing

## Local PostgreSQL

Start PostgreSQL with `make db-up`. The command waits for the database to accept connections. Stop it with `make db-down`. The Compose volume retains data between runs.

Use this SQLAlchemy async connection URL for a locally running API or tests.

```text
postgresql+asyncpg://payments:local-postgres-placeholder@127.0.0.1:5432/payments
```

Compose uses these defaults automatically. To customize them, copy `.env.example` to `.env` and update the connection URL to match. PostgreSQL initializes the database and credentials when the volume is first created.

For a test database with its own volume and host port, use a separate Compose project.

```sh
COMPOSE_PROJECT_NAME=payments-test POSTGRES_PORT=5433 make db-up
COMPOSE_PROJECT_NAME=payments-test make db-down
```

Point the test connection URL at port `5433`.
