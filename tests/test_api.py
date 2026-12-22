import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Provide a FastAPI TestClient backed by an isolated temporary SQLite DB."""
    db_file = tmp_path / "test_prices.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    with TestClient(app) as test_client:
        yield test_client


def test_health_and_metrics(client):
    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json() == {"status": "ok", "db": "connected"}

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "http_requests_total" in metrics_res.text or "process_" in metrics_res.text


def test_serve_index(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Sổ Giá Của Mẹ" in res.text


def test_create_products_with_and_without_barcode(client):
    res1 = client.post(
        "/api/products",
        json={
            "barcode": "8934563138165",
            "name": "Mì Hảo Hảo Tôm Chua Cay",
            "unit": "gói",
            "initial_price": 4500,
            "store": "Bách Hóa Xanh",
        },
    )
    assert res1.status_code == 201
    data1 = res1.json()
    assert data1["barcode"] == "8934563138165"
    assert data1["latest_price"] == 4500
    assert data1["previous_price"] is None
    assert len(data1["history"]) == 1

    # Multiple market items without barcode should be allowed (NULL is not unique-constrained)
    res2 = client.post(
        "/api/products",
        json={
            "name": "Rau muống",
            "unit": "bó",
            "initial_price": 12000,
            "store": "Chợ",
        },
    )
    assert res2.status_code == 201
    assert res2.json()["barcode"] is None

    res3 = client.post(
        "/api/products",
        json={
            "barcode": "   ",
            "name": "Thịt ba chỉ",
            "unit": "kg",
            "initial_price": 150000,
        },
    )
    assert res3.status_code == 201
    assert res3.json()["barcode"] is None


def test_duplicate_barcode_returns_409(client):
    payload = {
        "barcode": "8930000000001",
        "name": "Nước mắm Nam Ngư",
        "unit": "chai",
        "initial_price": 32000,
    }
    first = client.post("/api/products", json=payload)
    assert first.status_code == 201

    duplicate = client.post("/api/products", json=payload)
    assert duplicate.status_code == 409
    assert "tồn tại" in duplicate.json()["detail"].lower()


def test_lookup_barcode_200_and_404(client):
    not_found = client.get("/api/products/lookup", params={"barcode": "9999999999"})
    assert not_found.status_code == 404

    client.post(
        "/api/products",
        json={
            "barcode": "8931112223334",
            "name": "Sữa tươi Vinamilk",
            "unit": "lốc",
            "initial_price": 29000,
            "store": "Co.opmart",
        },
    )

    found = client.get("/api/products/lookup", params={"barcode": "8931112223334"})
    assert found.status_code == 200
    body = found.json()
    assert body["name"] == "Sữa tươi Vinamilk"
    assert body["latest_price"] == 29000


def test_search_vietnamese_accent_insensitive_including_d(client):
    client.post(
        "/api/products",
        json={"name": "Trứng gà ta", "unit": "chục", "initial_price": 35000},
    )
    client.post(
        "/api/products",
        json={"name": "Đường cát trắng", "unit": "kg", "initial_price": 26000},
    )
    client.post(
        "/api/products",
        json={"name": "Đậu hũ non", "unit": "hộp", "initial_price": 8000},
    )

    res_egg = client.get("/api/products/search", params={"q": "trung ga"})
    assert res_egg.status_code == 200
    names_egg = [item["name"] for item in res_egg.json()]
    assert "Trứng gà ta" in names_egg

    res_sugar = client.get("/api/products/search", params={"q": "duong cat"})
    assert res_sugar.status_code == 200
    names_sugar = [item["name"] for item in res_sugar.json()]
    assert "Đường cát trắng" in names_sugar

    res_accented = client.get("/api/products/search", params={"q": "Đậu hũ"})
    assert res_accented.status_code == 200
    assert res_accented.json()[0]["name"] == "Đậu hũ non"


def test_get_product_by_id_and_add_new_price_updates_latest(client):
    missing = client.get("/api/products/99999")
    assert missing.status_code == 404

    created = client.post(
        "/api/products",
        json={
            "name": "Cá thu",
            "unit": "kg",
            "initial_price": 180000,
            "store": "Chợ sáng",
        },
    )
    assert created.status_code == 201
    product_id = created.json()["id"]

    add_price = client.post(
        "/api/prices",
        json={
            "product_id": product_id,
            "price": 195000,
            "store": "Siêu thị",
        },
    )
    assert add_price.status_code == 201
    price_data = add_price.json()
    assert price_data["price"] == 195000
    assert price_data["store"] == "Siêu thị"
    assert len(price_data["bought_at"]) == 19  # YYYY-MM-DD HH:MM:SS

    detail = client.get(f"/api/products/{product_id}")
    assert detail.status_code == 200
    detail_data = detail.json()
    assert detail_data["latest_price"] == 195000
    assert detail_data["previous_price"] == 180000
    assert len(detail_data["history"]) == 2
    assert detail_data["history"][0]["price"] == 195000
    assert detail_data["history"][1]["price"] == 180000


def test_top_products_and_purchase_trends(client):
    first = client.post(
        "/api/products",
        json={"name": "Trứng gà", "unit": "vỉ", "initial_price": 1000},
    ).json()
    second = client.post(
        "/api/products",
        json={"name": "Rau muống", "unit": "bó", "initial_price": 2000},
    ).json()
    client.post(
        "/api/products",
        json={"name": "Món chưa mua", "unit": "kg"},
    )
    client.post(
        "/api/prices",
        json={"product_id": first["id"], "price": 1500},
    )

    top = client.get("/api/products/top")
    assert top.status_code == 200
    top_data = top.json()
    assert [item["id"] for item in top_data] == [first["id"], second["id"]]
    assert top_data[0]["purchase_count"] == 2
    assert top_data[0]["latest_price"] == 1500

    history = client.get(f"/api/products/{first['id']}/history")
    assert history.status_code == 200
    assert [item["price"] for item in history.json()] == [1000, 1500]
    assert client.get("/api/products/99999/history").status_code == 404

    trends = client.get("/api/analytics/trends")
    assert trends.status_code == 200
    assert trends.json() == [
        {
            "date": first["history"][0]["bought_at"][:10],
            "spending": 4500,
            "purchases": 3,
        }
    ]

    for index in range(11):
        client.post(
            "/api/products",
            json={"name": f"Món xếp hạng {index}", "initial_price": 500},
        )
    assert len(client.get("/api/products/top").json()) == 10


def test_bulk_delete_requires_password_and_removes_history(client, monkeypatch):
    first = client.post(
        "/api/products",
        json={"name": "Sữa tươi", "initial_price": 30000},
    ).json()
    second = client.post(
        "/api/products",
        json={"name": "Bánh mì", "initial_price": 5000},
    ).json()
    product_ids = [first["id"], second["id"]]
    payload = {"product_ids": product_ids, "password": "wrong"}

    monkeypatch.delenv("DELETE_PASSWORD", raising=False)
    unavailable = client.post("/api/products/bulk-delete", json=payload)
    assert unavailable.status_code == 503

    monkeypatch.setenv("DELETE_PASSWORD", "mật-khẩu-2026")
    rejected = client.post("/api/products/bulk-delete", json=payload)
    assert rejected.status_code == 401
    assert client.get(f"/api/products/{first['id']}").status_code == 200

    missing_product = client.post(
        "/api/products/bulk-delete",
        json={"product_ids": [first["id"], 99999], "password": "mật-khẩu-2026"},
    )
    assert missing_product.status_code == 404
    assert client.get(f"/api/products/{first['id']}").status_code == 200

    deleted = client.post(
        "/api/products/bulk-delete",
        json={"product_ids": product_ids + [first["id"]], "password": "mật-khẩu-2026"},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted_count": 2}
    assert client.get(f"/api/products/{first['id']}").status_code == 404
    assert client.get("/api/products/top").json() == []
    assert client.get("/api/analytics/trends").json() == []
