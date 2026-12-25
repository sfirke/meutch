"""The www hostname redirects to SERVER_NAME so logins aren't split between the two."""

import pytest

WWW = "https://www.localhost:5000"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("/login?next=/profile&x=a%20b", "/login?next=/profile&x=a%20b"),
        ("/no-such-page", "/no-such-page"),
        ("//evil.example/", "/evil.example/"),
    ],
)
def test_www_page_redirects_to_same_page_on_main_host(client, path, expected):
    path_info, _, query = path.partition("?")
    response = client.get(
        base_url=WWW, environ_overrides={"PATH_INFO": path_info, "QUERY_STRING": query}
    )

    assert response.status_code == 301
    assert response.location == f"https://localhost:5000{expected}"


@pytest.mark.parametrize(
    "base_url",
    ["https://localhost:5000", "https://10.0.0.1:8080", "https://www.other.example"],
)
def test_other_hosts_are_served_directly(client, base_url):
    assert client.get("/login", base_url=base_url).status_code == 200


def test_api_is_served_on_www(client):
    assert client.get("/api/v1/health", base_url=WWW).status_code == 200


def test_form_posts_are_not_redirected(client):
    response = client.post("/login", base_url=WWW, data={"email": "a@example.com", "password": "x"})

    assert response.status_code == 200


def test_no_redirect_without_server_name(app, client, monkeypatch):
    monkeypatch.setitem(app.config, "SERVER_NAME", None)

    assert client.get("/login", base_url=WWW).status_code == 200
