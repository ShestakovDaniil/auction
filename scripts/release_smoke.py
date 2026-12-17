import json
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

BASE = "http://127.0.0.1:8000"


class Client:
    def __init__(self):
        self.cookies = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))

    def request(self, method, path, payload=None, *, form=False, csrf=False):
        headers = {}
        body = None
        if payload is not None:
            if form:
                body = urlencode(payload).encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            else:
                body = json.dumps(payload).encode()
                headers["Content-Type"] = "application/json"
        if csrf:
            headers["X-CSRF-Token"] = next(cookie.value for cookie in self.cookies if cookie.name == "csrf_token")
        try:
            with self.opener.open(
                Request(BASE + path, data=body, headers=headers, method=method),
                timeout=10,
            ) as response:
                data = response.read()
                return response.status, json.loads(data) if data.startswith(b"{") else data
        except HTTPError as exc:
            raise RuntimeError(f"{method} {path}: HTTP {exc.code}: {exc.read()[:200]!r}") from exc

    def login(self, username, password):
        self.request("GET", "/login")
        csrf = next(c.value for c in self.cookies if c.name == "csrf_token")
        status, _ = self.request(
            "POST",
            "/login",
            {"identity": username, "password": password, "csrf_token": csrf},
            form=True,
        )
        assert status == 200, f"Login returned {status}"
        status, me = self.request("GET", "/api/users/me")
        assert status == 200 and me["username"] == username


def main():
    seller, buyer = Client(), Client()
    suffix = uuid4().hex[:12]
    password = secrets.token_urlsafe(24)

    assert seller.request("GET", "/health")[1] == {"status": "ok"}

    for client, role, prefix in (
        (seller, "seller", "seller"),
        (buyer, "buyer", "buyer"),
    ):
        username = f"smoke_{prefix}_{suffix}"
        status, _ = client.request(
            "POST",
            "/api/users",
            {
                "username": username,
                "email": f"{username}@example.org",
                "password": password,
                "role": role,
            },
        )
        assert status == 201
        client.login(username, password)

    status, lot = seller.request(
        "POST",
        "/api/lots",
        {"title": f"Smoke lot {suffix}", "start_price": "100.00"},
        csrf=True,
    )
    assert status == 201
    now = datetime.now()
    status, auction = seller.request(
        "POST",
        "/api/auctions",
        {
            "lot_id": lot["id"],
            "start_time": (now - timedelta(minutes=1)).isoformat(),
            "end_time": (now + timedelta(hours=1)).isoformat(),
        },
        csrf=True,
    )
    assert status == 201

    status, bid = buyer.request(
        "POST",
        f"/api/auctions/{auction['id']}/bids",
        {"amount": "120.00"},
        csrf=True,
    )
    assert status == 201
    status, actual = buyer.request("GET", f"/api/auctions/{auction['id']}")
    assert status == 200
    assert Decimal(str(actual["current_price"])) == Decimal("120.00")
    expensive_title = f"Smoke expensive {suffix}"
    status, expensive_lot = seller.request(
        "POST",
        "/api/lots",
        {"title": expensive_title, "start_price": "250.00"},
        csrf=True,
    )
    assert status == 201
    status, _ = seller.request(
        "POST",
        "/api/auctions",
        {
            "lot_id": expensive_lot["id"],
            "start_time": (now - timedelta(minutes=1)).isoformat(),
            "end_time": (now + timedelta(hours=1)).isoformat(),
        },
        csrf=True,
    )
    assert status == 201

    cheap_title = f"Smoke lot {suffix}"
    for sort, first, second in (
        ("price_asc", cheap_title, expensive_title),
        ("price_desc", expensive_title, cheap_title),
    ):
        status, page = buyer.request(
            "GET",
            "/?" + urlencode({"q": suffix, "status": "active", "sort": sort}),
        )
        assert status == 200
        assert page.index(first.encode()) < page.index(second.encode())
    print("Catalog sort OK")
    for lower, upper, included, excluded in (
        ("100", "200", cheap_title, expensive_title),
        ("200", "300", expensive_title, cheap_title),
    ):
        status, page = buyer.request(
            "GET",
            "/?"
            + urlencode(
                {
                    "q": suffix,
                    "status": "active",
                    "min_price": lower,
                    "max_price": upper,
                }
            ),
        )
        assert status == 200
        assert included.encode() in page
        assert excluded.encode() not in page
    print("Catalog price range OK")

    print(f"Smoke OK: lot={lot['id']} auction={auction['id']} bid={bid['id']}")


if __name__ == "__main__":
    main()
