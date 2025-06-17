# parcelry-common

Helpers shared by Parcelry's Python services: environment config, logging setup, an HTTP
client for internal endpoints and RabbitMQ event publishing/consuming.

> **1.x is in maintenance mode.** It only gets bug fixes and whatever is needed to keep
> existing services running. New work goes into 2.x on `main`; services should move there
> when they adopt service tokens.

## Install

    pip install "parcelry-common @ git+https://github.com/parcelry/parcelry-common@v1.6.1"

## Usage

```python
from parcelry_common import config, logging
from parcelry_common.events import Consumer, Publisher
from parcelry_common.http import CoreClient, ServiceError

logging.setup(config.env("LOG_LEVEL", "INFO"))

core = CoreClient(config.env("CORE_API_URL", required=True), config.env("INTERNAL_API_TOKEN", required=True))
try:
    customer = core.get_customer(customer_id)
except ServiceError as exc:
    print(exc.status, exc.code, exc.message)

Publisher(config.env("AMQP_URL")).publish("order.created", {"order_id": "..."})


def handle(event):
    print(event.type, event.data)


Consumer(config.env("AMQP_URL"), "mailer.events", ["order.*", "shipment.shipped"], handle).run_forever()
```

The handler is called once per message. Raise to have the message redelivered.

## Development

    pip install -e ".[dev]"
    pytest
