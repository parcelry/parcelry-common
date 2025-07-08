# Changelog

## 2.2.0 - 2025-07-08

### Added
- `parcelry_common.logging.JsonFormatter`; `logging.setup()` writes JSON lines by default
  (`json_logs=False` keeps the plain format for local runs).
- `Publisher` waits for broker confirms.

## 2.1.0 - 2025-04-03

### Added
- Typed clients: `InventoryClient` (`reserve`, `release`, `availability`), `ShippingClient`
  (`list_shipments`, `quote_rate`) and `CoreClient` (`get_order`, `get_customer`).
- `InsufficientStock`, raised by `InventoryClient.reserve` on a 409 `insufficient_stock`.

### Changed
- `InternalServiceClient` is now `ServiceClient`. The old name still works.

## 2.0.1 - 2025-02-19

### Fixed
- Envelopes carry the v1 keys (`event`, `timestamp`, `payload`) again next to the v2 ones, so
  consumers on parcelry-common 1.x keep working.

## 2.0.0 - 2025-02-11

Breaking release. 1.x keeps getting fixes on the `release/1.x` branch.

### Added
- `parcelry_common.auth`: service tokens (`mint_service_token`, `verify_service_token`).
- `parcelry_common.clients`: httpx-based client that sends a service token on every request.
- `parcelry_common.events.Envelope`: the v2 event envelope with `id`, `version`, `source` and
  `correlation_id`. `Publisher.publish()` takes an envelope, consumers receive one.
- `parcelry_common.errors`: one place for all exceptions.

### Changed
- `parcelry_common.config` is now `parcelry_common.settings`. Importing the old name warns.

### Removed
- `parcelry_common.http`. `parcelry_common.compat.InternalClient` covers services that still
  send `X-Internal-Token`; it is deprecated.
- The `requests` dependency.

## 1.5.0 - 2024-10-01

### Added
- Failed messages are retried up to 5 times (`x-retry-count` header) with a growing delay and
  dead-lettered after that. `Consumer` takes `max_attempts` and `retry_delay`.
- Integration tests against a real RabbitMQ (set `AMQP_URL`).

### Changed
- Python 3.8 is no longer supported.
- Linting moved from flake8 to ruff.

## 1.4.2 - 2024-07-11

### Fixed
- Messages that cannot be decoded are rejected straight away instead of being redelivered.

## 1.4.1 - 2024-07-03

### Fixed
- `Consumer.stop()` can be called from another thread or a signal handler.

## 1.4.0 - 2024-06-18

### Added
- Dead-lettering: `Consumer` declares `parcelry.dlx` and `<queue>.dead`. Pass
  `dead_letter=False` to opt out.

## 1.3.0 - 2024-05-30

### Added
- `Consumer.run_forever()` reconnects with backoff when the broker connection drops.
- `Publisher.publish()` reconnects once when the connection has gone stale.

## 1.2.0 - 2024-04-11

### Added
- `http.CoreClient` with `get_customer()` and `get_order()`.

## 1.1.0 - 2024-03-21

### Added
- `InternalClient` retries GET requests on 502/503/504 and connection errors.
- `ServiceError.code` and `.message` are read from the platform error body.

## 1.0.0 - 2024-02-13

First release. Config, logging, HTTP and event helpers moved out of the monolith.
