# Changelog

## 1.1.0 - 2024-03-21

### Added
- `InternalClient` retries GET requests on 502/503/504 and connection errors.
- `ServiceError.code` and `.message` are read from the platform error body.

## 1.0.0 - 2024-02-13

First release. Config, logging, HTTP and event helpers moved out of the monolith.
