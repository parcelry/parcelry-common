# Changelog

## 1.6.1 - 2025-06-17

### Fixed
- Events without an `id` get a UUID-shaped derived id, so it fits the same column as v2 ids.

## 1.6.0 - 2025-03-06

### Added
- `events.decode()` reads the v2 envelope (`id`, `type`, `occurred_at`, `data`) as well as the
  v1 form. `Event.id` is the envelope id when there is one.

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
