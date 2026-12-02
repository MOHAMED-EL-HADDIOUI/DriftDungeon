from pathlib import Path

import pytest

from driftdungeon.kafka_adapter import client_config, read_topic
from driftdungeon.models import KafkaOptions


def test_kafka_config_does_not_require_broker() -> None:
    options = KafkaOptions(bootstrap_servers="localhost:9092", topic="events")
    config = client_config(options)
    assert config["bootstrap.servers"] == "localhost:9092"
    assert config["group.id"] == "driftdungeon"
    assert config["enable.auto.commit"] is False
    assert "sasl.password" not in config


def test_kafka_sasl_config() -> None:
    options = KafkaOptions(
        bootstrap_servers="broker:9092",
        topic="events",
        security_protocol="SASL_SSL",
        sasl_mechanism="PLAIN",
        sasl_username="user",
        sasl_password="secret",
        ssl_ca_location=Path("ca.pem"),
    )
    config = client_config(options)
    assert config["sasl.mechanism"] == "PLAIN"
    assert config["ssl.ca.location"] == "ca.pem"


def test_kafka_limit_is_validated_before_import_or_connection() -> None:
    with pytest.raises(ValueError, match="limit"):
        list(read_topic(KafkaOptions(bootstrap_servers="localhost:9092", topic="events"), limit=0))


class FakeMessage:
    def __init__(self, value: bytes | None, offset: int = 0, error=None) -> None:
        self.value_bytes = value
        self.offset_value = offset
        self.error_value = error

    def error(self):
        return self.error_value

    def value(self) -> bytes | None:
        return self.value_bytes

    def offset(self) -> int:
        return self.offset_value


class FakeConsumer:
    def __init__(self, messages: list[FakeMessage | None]) -> None:
        self.messages = iter(messages)
        self.closed = False

    def subscribe(self, _topics: list[str]) -> None:
        pass

    def poll(self, _timeout: float) -> FakeMessage | None:
        return next(self.messages, None)

    def close(self) -> None:
        self.closed = True


def test_snapshot_uses_poll_budget_and_closes_after_bad_payload(monkeypatch) -> None:
    consumer = FakeConsumer([None, FakeMessage(b'{"id": 1}'), FakeMessage(b"not-json")])
    monkeypatch.setattr("driftdungeon.kafka_adapter._consumer", lambda _options: consumer)
    options = KafkaOptions(bootstrap_servers="broker:9092", topic="events", max_polls=10)
    records = read_topic(options, limit=10)
    assert next(records) == {"id": 1}
    with pytest.raises(ValueError, match="not JSON"):
        next(records)
    assert consumer.closed


def test_tombstones_and_limit_are_bounded(monkeypatch) -> None:
    consumer = FakeConsumer([FakeMessage(None), FakeMessage(b'{"id": 1}')])
    monkeypatch.setattr("driftdungeon.kafka_adapter._consumer", lambda _options: consumer)
    options = KafkaOptions(bootstrap_servers="broker:9092", topic="events")
    assert list(read_topic(options, limit=2)) == [{"id": 1}]
    assert consumer.closed
    with pytest.raises(ValueError, match="limit"):
        list(read_topic(options, limit=1_000_001))


def test_partition_end_is_not_a_fatal_consume_error(monkeypatch) -> None:
    confluent_kafka = pytest.importorskip("confluent_kafka")
    KafkaError = confluent_kafka.KafkaError

    eof = KafkaError(KafkaError._PARTITION_EOF)
    consumer = FakeConsumer([FakeMessage(None, error=eof), FakeMessage(b'{"id": 1}')])
    monkeypatch.setattr("driftdungeon.kafka_adapter._consumer", lambda _options: consumer)
    options = KafkaOptions(bootstrap_servers="broker:9092", topic="events", max_polls=2)
    assert list(read_topic(options, limit=1)) == [{"id": 1}]
    assert consumer.closed


def test_actual_broker_error_is_not_silenced(monkeypatch) -> None:
    confluent_kafka = pytest.importorskip("confluent_kafka")
    KafkaError = confluent_kafka.KafkaError

    error = KafkaError(KafkaError.UNKNOWN_TOPIC_OR_PART)
    consumer = FakeConsumer([FakeMessage(None, error=error)])
    monkeypatch.setattr("driftdungeon.kafka_adapter._consumer", lambda _options: consumer)
    options = KafkaOptions(bootstrap_servers="broker:9092", topic="events")
    with pytest.raises(ValueError, match="Kafka consume error"):
        list(read_topic(options, limit=1))
    assert consumer.closed


@pytest.mark.integration
def test_kafka_broker_round_trip() -> None:
    """Opt-in integration: set DRIFTDUNGEON_KAFKA_BOOTSTRAP and DRIFTDUNGEON_KAFKA_TOPIC."""
    import os

    bootstrap = os.getenv("DRIFTDUNGEON_KAFKA_BOOTSTRAP")
    topic = os.getenv("DRIFTDUNGEON_KAFKA_TOPIC")
    if not bootstrap or not topic:
        pytest.skip("Kafka integration not configured; no broker was contacted")
    options = KafkaOptions(bootstrap_servers=bootstrap, topic=topic)
    records = list(read_topic(options, limit=1))
    assert all(isinstance(record, dict) for record in records)
