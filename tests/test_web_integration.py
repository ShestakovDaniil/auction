"""End-to-end HTTP tests against isolated SQLAlchemy-backed test sessions."""

from datetime import datetime, timedelta

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.auth import create_access_token, hash_password
from app.db import get_db
from app.main import app
from app.schemas import AuctionCreate, BidCreate, LotCreate
from app.services import create_auction, create_lot, place_bid


@pytest.fixture
def http_client(db):
    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app, base_url="http://localhost", follow_redirects=False) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def test_health_swagger_and_authentication_gate(http_client):
    assert http_client.get("/health").json() == {"status": "ok"}
    schema = http_client.get("/openapi.json")
    assert schema.status_code == 200
    assert "/api/lots/{lot_id}/favorite" in schema.json()["paths"]
    assert "/api/users/me/favorites" in schema.json()["paths"]
    assert http_client.get("/docs").status_code == 200
    protected = http_client.get("/")
    assert protected.status_code == 303
    assert protected.headers["location"].startswith("/login?")


@pytest.mark.parametrize("identity", ["buyer", "buyer@example.org"])
def test_login_by_username_or_email_and_dashboard(http_client, db, actors, identity):
    _, buyer, _, _ = actors
    buyer.hashed_password = hash_password("CorrectPassword123")
    db.commit()
    page = http_client.get("/login")
    assert page.status_code == 200
    token = http_client.cookies.get("csrf_token")
    assert token
    login = http_client.post("/login", data={"identity": identity, "password": "CorrectPassword123", "csrf_token": token, "next": "/dashboard"})
    assert login.status_code == 303
    assert login.headers["location"] == "/dashboard"
    assert http_client.cookies.get("access_token")
    dashboard = http_client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "buyer" in dashboard.text


def test_login_invalid_password_does_not_set_auth_cookie(http_client, db, actors):
    _, buyer, _, _ = actors
    buyer.hashed_password = hash_password("CorrectPassword123")
    db.commit()
    http_client.get("/login")
    wrong = http_client.post("/login", data={"identity": "buyer", "password": "wrong", "csrf_token": http_client.cookies.get("csrf_token")})
    assert wrong.status_code == 400
    assert not http_client.cookies.get("access_token")


def test_catalog_search_and_status_filter(http_client, db, actors):
    seller, buyer, _, _ = actors
    lot = create_lot(db, seller, LotCreate(title="Unique Antique Camera", start_price="100"))
    create_auction(
        db,
        seller,
        AuctionCreate(
            lot_id=lot.id,
            start_time=datetime.now() - timedelta(minutes=1),
            end_time=datetime.now() + timedelta(hours=1),
        ),
    )
    http_client.cookies.set("access_token", create_access_token(buyer))
    visible = http_client.get("/?q=Antique&status=active")
    assert visible.status_code == 200
    assert "Unique Antique Camera" in visible.text
    absent = http_client.get("/?q=NoSuchProduct&status=active")
    assert absent.status_code == 200
    assert "Unique Antique Camera" not in absent.text


def test_catalog_sort_by_current_price(http_client, db, actors):
    seller, buyer, _, _ = actors
    for title, price in (("Sort Low", "50"), ("Sort Mid", "100"), ("Sort High", "200")):
        lot = create_lot(db, seller, LotCreate(title=title, start_price=price))
        create_auction(
            db,
            seller,
            AuctionCreate(
                lot_id=lot.id,
                start_time=datetime.now() - timedelta(minutes=1),
                end_time=datetime.now() + timedelta(hours=1),
            ),
        )

    http_client.cookies.set("access_token", create_access_token(buyer))
    for sort, titles in (
        ("price_asc", ("Sort Low", "Sort Mid", "Sort High")),
        ("price_desc", ("Sort High", "Sort Mid", "Sort Low")),
    ):
        response = http_client.get(f"/?q=Sort&status=active&sort={sort}")
        assert response.status_code == 200
        positions = [response.text.index(f">{title}</a>") for title in titles]
        assert positions == sorted(positions)

    sorted_page = http_client.get("/?sort=price_asc")
    assert sorted_page.status_code == 200
    assert 'class="button button-ghost" href="/"' in sorted_page.text


def test_structured_logs_do_not_contain_secrets(http_client):
    import json
    import logging
    from io import StringIO

    from sqlalchemy.exc import SQLAlchemyError

    from app.structured_logging import JsonFormatter

    password = "PRIVATE_PASSWORD_SENTINEL"
    token = "PRIVATE_TOKEN_SENTINEL"
    db_secret = "PRIVATE_DB_SECRET_SENTINEL"

    output = StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonFormatter())
    app_logger = logging.getLogger("auction_lab")
    app_logger.addHandler(handler)

    class BrokenDB:
        def execute(self, _query):
            raise SQLAlchemyError(f"database password: {db_secret}")

    def broken_db():
        yield BrokenDB()

    try:
        # Пароль в теле, токен в URL и заголовке не должны попасть в журнал.
        response = http_client.post(
            f"/version?token={token}",
            json={"password": password},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 405

        app.dependency_overrides[get_db] = broken_db
        failed_health = http_client.get("/health")
        assert failed_health.status_code == 503

        # Даже случайная попытка записать секрет обычным сообщением
        # должна превратиться в безопасное application_event.
        app_logger.warning("password=%s", password)
    finally:
        app_logger.removeHandler(handler)

    journal = output.getvalue()
    assert password not in journal
    assert token not in journal
    assert db_secret not in journal

    entries = [json.loads(line) for line in journal.splitlines()]
    assert any(item["event"] == "http_request" and item["operation"] == "/version" and item["status_code"] == 405 for item in entries)
    assert any(
        item["event"] == "db_health_failed" and item["component"] == "database" and item["request_id"] == failed_health.headers["X-Request-ID"]
        for item in entries
    )
    assert any(item["event"] == "application_event" for item in entries)


def _metric_value(body: str, name: str) -> float:
    for line in body.splitlines():
        if line.startswith(name + " "):
            return float(line.rsplit(" ", 1)[1])
    raise AssertionError(f"Metric {name} not found")


def test_metrics_track_requests_health_and_committed_bids(http_client, db, actors):
    seller, buyer, _, _ = actors

    assert http_client.get("/health").status_code == 200
    before = http_client.get("/metrics")
    assert before.status_code == 200
    assert _metric_value(before.text, "auction_app_ready") == 1
    assert 'auction_http_requests_total{method="GET",operation="/health",status="200"}' in before.text
    assert any(line.startswith("auction_http_request_duration_seconds_bucket{") and 'operation="/health"' in line for line in before.text.splitlines())

    initial_bids = _metric_value(before.text, "auction_bids_committed_total")
    lot = create_lot(db, seller, LotCreate(title="Metric test lot", start_price="100"))
    auction = create_auction(
        db,
        seller,
        AuctionCreate(
            lot_id=lot.id,
            start_time=datetime.now() - timedelta(minutes=1),
            end_time=datetime.now() + timedelta(hours=1),
        ),
    )

    with pytest.raises(HTTPException):
        place_bid(db, seller, auction.id, BidCreate(amount="120"))
    assert _metric_value(http_client.get("/metrics").text, "auction_bids_committed_total") == initial_bids

    place_bid(db, buyer, auction.id, BidCreate(amount="120"))
    assert _metric_value(http_client.get("/metrics").text, "auction_bids_committed_total") == initial_bids + 1

    class BrokenDB:
        def execute(self, _query):
            raise SQLAlchemyError("unavailable")

    original_override = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = lambda: BrokenDB()
    try:
        assert http_client.get("/health").status_code == 503
        failed = http_client.get("/metrics").text
        assert _metric_value(failed, "auction_app_ready") == 0
        assert 'auction_http_errors_total{operation="/health",status="503"}' in failed
    finally:
        app.dependency_overrides[get_db] = original_override

    assert http_client.get("/health").status_code == 200
    assert _metric_value(http_client.get("/metrics").text, "auction_app_ready") == 1


def test_catalog_price_range_and_validation(http_client, db, actors):
    seller, buyer, _, _ = actors
    for title, price in (
        ("Range Low", "50.00"),
        ("Range Middle", "100.00"),
        ("Range High", "200.00"),
    ):
        lot = create_lot(db, seller, LotCreate(title=title, start_price=price))
        create_auction(
            db,
            seller,
            AuctionCreate(
                lot_id=lot.id,
                start_time=datetime.now() - timedelta(minutes=1),
                end_time=datetime.now() + timedelta(hours=1),
            ),
        )

    http_client.cookies.set("access_token", create_access_token(buyer))

    response = http_client.get("/?q=Range&status=active&sort=price_asc&min_price=75&max_price=150")
    assert response.status_code == 200
    assert "Range Middle" in response.text
    assert "Range Low" not in response.text
    assert "Range High" not in response.text
    assert 'name="min_price"' in response.text
    assert 'name="max_price"' in response.text

    redirected = http_client.get("/?page=99&q=Range&status=active&sort=price_asc&min_price=75&max_price=150")
    assert redirected.status_code == 303
    assert "min_price=75" in redirected.headers["location"]
    assert "max_price=150" in redirected.headers["location"]
    assert "sort=price_asc" in redirected.headers["location"]

    for query in ("min_price=-1", "max_price=1.001", "min_price=200&max_price=100"):
        assert http_client.get("/?" + query).status_code == 422
