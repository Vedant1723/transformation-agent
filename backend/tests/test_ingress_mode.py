from types import SimpleNamespace
import pytest
from starlette.requests import Request
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.core.deployment import validate_environment
from app.core.gateway_identity import gateway_user


@pytest.fixture
def ingress(monkeypatch):
    settings = {'AUTH_MODE': 'ingress', 'INGRESS_CHANNEL_NAME': 'demo-channel',
                'INGRESS_SERVICE_ID': 'demo-service', 'INGRESS_SHARED_SUBJECT': 'shared'}
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('GATEWAY_SHARED_SECRET', raising=False)
    return settings


def req(headers):
    return Request({'type': 'http', 'headers': [(k.encode(), v.encode()) for k, v in headers]})


HEADERS = [('x-channel-name', 'demo-channel'), ('x-service-id', 'demo-service')]


def test_no_secret_required_at_startup(ingress):
    validate_environment({**ingress, 'APP_ENV': 'production',
        'DATABASE_URL': 'sqlite://', 'CORS_ORIGINS': 'https://example.test'})


def test_shared_identity_without_gateway_key(ingress):
    observed = []
    user = SimpleNamespace(id=7)
    def lookup(statement):
        observed.append(statement.compile().params)
        return user
    assert gateway_user(req(HEADERS + [('x-authenticated-user', 'spoofed')]), SimpleNamespace(scalar=lookup, expunge=lambda user: None, rollback=lambda: None)) is user
    assert 'shared' in observed[0].values()
    assert 'spoofed' not in observed[0].values()


@pytest.mark.parametrize('headers', [[], HEADERS[:1],
    [('x-channel-name', 'wrong'), HEADERS[1]], HEADERS + [HEADERS[0]]])
def test_invalid_headers_rejected(ingress, headers):
    with pytest.raises(HTTPException) as caught:
        gateway_user(req(headers), None)
    assert caught.value.status_code == 403


def test_unknown_or_inactive_shared_user_rejected(ingress):
    with pytest.raises(HTTPException) as caught:
        gateway_user(req(HEADERS), SimpleNamespace(scalar=lambda _: None))
    assert caught.value.status_code == 403


def test_missing_configuration_rejected():
    with pytest.raises(RuntimeError, match='INGRESS_CHANNEL_NAME'):
        validate_environment({'AUTH_MODE': 'ingress'})


def test_ingress_application_creation(ingress):
    from app.application import create_application
    assert TestClient(create_application()).get('/health').status_code == 200


def test_who_asks_is_known_without_a_transaction_that_stays_open(monkeypatch):
    """Reading a document or saving to Sculpt can take longer than a proxy lets a connection stand still."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool
    from app.core.gateway_identity import gateway_user
    from app.database.base import Base
    from app.models.user import UserModel
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine)
    for name, value in {'AUTH_MODE': 'ingress', 'INGRESS_CHANNEL_NAME': 'C', 'INGRESS_SERVICE_ID': 'S', 'INGRESS_SHARED_SUBJECT': 'service'}.items():
        monkeypatch.setenv(name, value)
    with Session(engine) as db:
        db.add(UserModel(username='service', email='service@example.test', password_hash='!disabled'))
        db.commit()
        request = type('Request', (), {'headers': type('Headers', (), {'getlist': staticmethod(lambda name: [{'x-channel-name': 'C', 'x-service-id': 'S'}[name]])})})
        user = gateway_user(request, db)
        assert (user.id, user.username) == (1, 'service') and not db.in_transaction()
