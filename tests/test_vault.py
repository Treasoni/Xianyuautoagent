"""Copy only public template fields, fail closed on bad data and conflicts."""
import pytest
from fish import vault

PATH = "/api/assist/vault"
SHOP = {"name": "春日小铺", "channel": "partner", "reference": "MATERIAL",
        "checks": {"orders": "documented"}, "expires": "2030-12-31"}
ITEM = {"delivery": "parcel", "name": "杯垫", "variant": "绿色", "price": 1200, "floor": 800,
        "shipping": 100, "stock": 17, "faq": "手工制作"}


def make(client):
    shop = client.post("/api/assist/accounts", json=SHOP).json()
    client.post("/api/assist/products", json=dict(ITEM, account_id=shop["id"])).raise_for_status()
    return client.get(PATH).json()


def test_only_templates_and_copy_without_permissions(client):
    assert client.get(PATH).status_code == 409
    data = make(client)
    assert set(data) == {"format", "created", "accounts"}
    assert data["format"] == "yuban-assist/1"
    assert data["accounts"] == [{"name": SHOP["name"], "products": [ITEM]}]
    assert client.get(PATH).headers["cache-control"] == "no-store"
    before = client.get("/api/assist").json()
    client.post("/api/assist/pause", json={"paused": True}).raise_for_status()
    body = {"prefix": "新", "confirm": "copy", "snapshot": data}
    assert client.post(PATH, json=body).json() == {"accounts": 1, "products": 1}
    assert client.post(PATH, json=body).status_code == 409
    after = client.get("/api/assist").json()
    assert after["paused"]
    original, copy = after["accounts"]
    assert original == before["accounts"][0]
    assert copy["name"] == "新" + SHOP["name"]
    assert copy["blocked"] and copy["channel"] == "local" and copy["id"] != original["id"]
    assert set(copy["checks"].values()) == {"pending"}
    assert not any(copy[k] for k in ("scope", "edition", "reference", "expires"))
    first, second = after["products"]
    assert first == before["products"][0]
    assert first["id"] != second["id"] and second["account_id"] == copy["id"]
    assert second == dict(ITEM, account_id=copy["id"], id=second["id"], version=1)
    assert SHOP["name"] not in client.get("/api/backup").text


def test_name_collision_rolls_back_whole_batch(client):
    data = make(client)
    data["accounts"].insert(0, {"name": "夏", "products": [ITEM]})
    before = client.get("/api/assist").json()
    assert client.post(PATH, json={"confirm": "copy", "snapshot": data}).status_code == 409
    assert client.get("/api/assist").json() == before


def test_copy_never_restores_or_reassigns_listing_links(client):
    original_data = make(client)
    first = client.get("/api/assist").json()
    shop = first["accounts"][0]
    product = first["products"][0]
    client.post("/api/readonly/mapping", json={
        "account_id": shop["id"], "account_version": shop["version"],
        "product_id": product["id"], "version": product["version"], "provider_item": "123",
    }).raise_for_status()
    snapshot = client.get(PATH).json()
    assert snapshot["accounts"] == original_data["accounts"]
    client.post(PATH, json={"prefix": "新", "confirm": "copy", "snapshot": snapshot}).raise_for_status()
    new = client.get("/api/assist").json()["accounts"][1]
    assert client.get(f"/api/readonly/{new['id']}/mappings").json() == []
    prior = client.get(f"/api/readonly/{shop['id']}/mappings").json()
    assert len(prior) == 1 and prior[0]["provider_item"] == "123"


def test_export_is_app_only_and_bounded(client, tmp_path, monkeypatch):
    make(client)
    assert client.get(PATH, headers={"X-Requested-With": ""}).status_code == 403
    assert client.get(PATH, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    monkeypatch.setattr(vault, "LIMIT", 1)
    result = client.get(PATH)
    assert result.status_code == 413 and SHOP["name"] not in result.text
    assert not list(tmp_path.rglob("*.json"))


def test_reject_long_or_duplicate_import_aliases(client):
    data = make(client)
    before = client.get("/api/assist").json()
    data["accounts"][0]["name"] = "新" * 40
    assert client.post(PATH, json={"confirm": "copy", "prefix": "副本", "snapshot": data}).status_code == 422
    data["accounts"] *= 2
    assert client.post(PATH, json={"confirm": "copy", "snapshot": data}).status_code == 422
    assert client.get("/api/assist").json() == before


@pytest.mark.parametrize("change", [
    {"version": 5}, {"account_id": "0" * 32}, {"stock": False}, {"floor": 1201},
    {"faq": "https://example.invalid/"}, {"mapping": "unknown"}, {"name": " "},
])
def test_reject_injected_and_invalid_templates(client, change):
    data = make(client)
    data["accounts"][0]["products"][0].update(change)
    result = client.post(PATH, json={"prefix": "新", "confirm": "copy", "snapshot": data})
    assert result.status_code == 422 and "example.invalid" not in result.text
    assert len(client.get("/api/assist").json()["accounts"]) == 1


def test_refuse_incompatible_files_and_access_after_logout(client):
    data = make(client)
    assert client.post(PATH, json={"snapshot": data}).status_code == 422
    for invalid in (dict(data, format="fish/1"), dict(data, accounts=[]), dict(data, created="bad"),
                    dict(data, accounts=[dict(data["accounts"][0], channel="partner")])):
        assert client.post(PATH, json={"confirm": "copy", "snapshot": invalid}).status_code == 422
    assert client.post(PATH, content=b"{" * 128).status_code == 422
    assert client.post(PATH, content=b"x" * (2 * 1024 * 1024 + 1)).status_code == 413
    client.post("/api/logout", json={}).raise_for_status()
    assert client.get(PATH).status_code == 401
    assert client.post(PATH, json={"confirm": "copy", "snapshot": data}).status_code == 401
