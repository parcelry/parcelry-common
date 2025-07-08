# parcelry-common

Building blocks shared by Parcelry's Python services: service-to-service auth, HTTP clients
for internal endpoints, the event envelope with a RabbitMQ publisher and consumer, settings
and logging helpers.

2.x is not compatible with 1.x. See CHANGELOG.md for what moved. 1.x lives on `release/1.x`.

## Install

    pip install "parcelry-common @ git+https://github.com/parcelry/parcelry-common@v2.2.0"

## Calling another service

```python
from parcelry_common import settings
from parcelry_common.clients import InventoryClient
from parcelry_common.errors import InsufficientStock, ServiceError

inventory = InventoryClient(
    settings.env("INVENTORY_URL", required=True),
    service_name="core-api",
    secret=settings.env("SERVICE_AUTH_SECRET", required=True),
)
try:
    reservation = inventory.reserve(order_id, customer_id, [{"sku": "TEE-M", "quantity": 2}])
except InsufficientStock as exc:
    short = exc.details  # [{"sku": ..., "requested": ..., "available": ...}]
except ServiceError as exc:
    print(exc.status, exc.code, exc.message)
```

Every request carries a short-lived service token (`parcelry_common.auth`). To protect your
own `/internal/*` endpoints:

```python
from parcelry_common.auth import verify_service_token

claims = verify_service_token(token, secret, audience="core-api")  # raises AuthError
```

## Events

```python
from parcelry_common.events import Consumer, Envelope, Publisher

publisher = Publisher(settings.env("AMQP_URL"))
publisher.publish(Envelope.new("order.confirmed", {"order_id": order_id}, source="core-api"))


def handle(envelope):
    print(envelope.id, envelope.type, envelope.data)


Consumer(settings.env("AMQP_URL"), "core.events", ["shipment.*"], handle).run_forever()
```

A handler that raises gets the message again; after the last attempt the message goes to
`<queue>.dead`. Messages can arrive more than once, so de-duplicate on `envelope.id`.

## Development

    pip install -e ".[dev]"
    pytest

Set `AMQP_URL` to also run the tests that need a broker:

    docker run -d --rm -p 5672:5672 rabbitmq:3.13
    AMQP_URL=amqp://guest:guest@localhost:5672/%2F pytest
