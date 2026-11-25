"""Bounded Kafka/Redpanda JSON-object snapshots."""

import json
import time
from collections.abc import Iterator
from typing import Any

from driftdungeon.errors import ConfigurationError, DataError
from driftdungeon.models import KafkaOptions, Record

MAX_SNAPSHOT_RECORDS = 1_000_000


def client_config(options: KafkaOptions) -> dict[str, Any]:
    """Translate validated options without opening a network connection."""
    config: dict[str, Any] = {
        "bootstrap.servers": options.bootstrap_servers,
        "group.id": options.group_id,
        "security.protocol": options.security_protocol,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
        "enable.partition.eof": True,
        "socket.timeout.ms": int(options.poll_timeout_seconds * 1000),
        "fetch.message.max.bytes": options.max_message_bytes + 1024,
        "queued.max.messages.kbytes": max(1, options.max_message_bytes // 1024 * 4),
    }
    if options.sasl_mechanism:
        config["sasl.mechanism"] = options.sasl_mechanism
        config["sasl.username"] = options.sasl_username
        config["sasl.password"] = options.sasl_password
    if options.ssl_ca_location:
        config["ssl.ca.location"] = str(options.ssl_ca_location)
    return config


def _consumer(options: KafkaOptions) -> Any:
    try:
        from confluent_kafka import Consumer
    except ImportError as exc:
        raise ConfigurationError(
            "Kafka support requires the optional dependency: pip install 'driftdungeon[kafka]'"
        ) from exc
    return Consumer(client_config(options))


def read_topic(options: KafkaOptions, limit: int = 1000) -> Iterator[Record]:
    """Yield a bounded snapshot, never a continuous or exactly-once delivery stream.

    Empty polls consume ``max_polls``; tombstones are skipped. The broker/client close
    duration is library-controlled, so the application deadline covers polling only.
    """
    if not 1 <= limit <= MAX_SNAPSHOT_RECORDS:
        raise ValueError(f"limit must be between 1 and {MAX_SNAPSHOT_RECORDS:,}")
    consumer = _consumer(options)
    received = 0
    polls = 0
    started = time.monotonic()
    try:
        consumer.subscribe([options.topic])
        while received < limit and polls < options.max_polls:
            elapsed = time.monotonic() - started
            if elapsed >= options.snapshot_deadline_seconds:
                raise DataError("Kafka snapshot deadline exceeded")
            timeout = min(options.poll_timeout_seconds, options.snapshot_deadline_seconds - elapsed)
            message = consumer.poll(timeout)
            polls += 1
            if message is None:
                continue
            error = message.error()
            if error is not None:
                # Partition EOF is a notification, not a delivery failure. Keep consuming
                # other partitions until the explicit poll or deadline budget is exhausted.
                if error.code() == -191:  # confluent_kafka.KafkaError._PARTITION_EOF
                    continue
                raise DataError(f"Kafka consume error: {error}")
            raw = message.value()
            if raw is None:
                continue
            if len(raw) > options.max_message_bytes:
                raise DataError(
                    f"Kafka message at offset {message.offset()} exceeds the "
                    f"{options.max_message_bytes:,}-byte limit"
                )
            try:
                value = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise DataError(f"Kafka message at offset {message.offset()} is not JSON") from exc
            if not isinstance(value, dict):
                raise DataError(f"Kafka message at offset {message.offset()} is not a JSON object")
            yield value
            received += 1
    finally:
        consumer.close()
