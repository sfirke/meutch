"""The association files iOS and Android read before opening share links in the app."""

import pytest

IOS_PATH = "/.well-known/apple-app-site-association"
ANDROID_PATH = "/.well-known/assetlinks.json"


@pytest.mark.parametrize("path", [IOS_PATH, ANDROID_PATH])
def test_not_found_until_configured(client, path):
    assert client.get(path).status_code == 404


def test_ios_association_covers_only_share_links(client, app, monkeypatch):
    monkeypatch.setitem(app.config, "IOS_APP_ID", "TEAM123456.com.meutch.app")

    response = client.get(IOS_PATH)

    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert response.get_json()["applinks"]["details"] == [
        {"appIDs": ["TEAM123456.com.meutch.app"], "components": [{"/": "/share/*"}]}
    ]


def test_android_association_lists_the_signing_certificates(client, app, monkeypatch):
    monkeypatch.setitem(app.config, "ANDROID_CERT_FINGERPRINTS", ["AA:BB", "CC:DD"])

    response = client.get(ANDROID_PATH)

    assert response.status_code == 200
    target = response.get_json()[0]["target"]
    assert target["package_name"] == "com.meutch.app"
    assert target["sha256_cert_fingerprints"] == ["AA:BB", "CC:DD"]
