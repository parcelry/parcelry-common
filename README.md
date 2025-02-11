# parcelry-common

Building blocks shared by Parcelry's Python services: service-to-service auth, HTTP clients
for internal endpoints, the event envelope with a RabbitMQ publisher and consumer, settings
and logging helpers.

2.x is not compatible with 1.x. See CHANGELOG.md for what moved. 1.x lives on `release/1.x`.

## Install

    pip install "parcelry-common @ git+https://github.com/parcelry/parcelry-common@v2.0.0"

## Development

    pip install -e ".[dev]"
    pytest
