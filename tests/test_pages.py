"""Page rendering, static assets and security-header tests."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("path", "expected_text"),
    [
        ("/", "RepoRead AI"),
        ("/dashboard", "Analysis workspace"),
        ("/pr-studio", "Public Relations Studio"),
        ("/settings", "Configuration at a glance"),
        ("/history", "History"),
    ],
)
def test_pages_render(client, path, expected_text):
    response = client.get(path)
    assert response.status_code == 200
    assert response.content_type.startswith("text/html")
    html = response.get_data(as_text=True)
    assert expected_text in html
    assert "css/style.css" in html


def test_pages_link_local_javascript_assets(client):
    html = client.get("/dashboard").get_data(as_text=True)
    assert "js/api.js" in html
    assert "js/markdown.js" in html
    assert "js/app.js" in html
    assert "js/dashboard.js" in html
    assert "js/chat.js" in html
    assert "css/studio.css" in html
    assert "mermaid" in html.lower()


def test_primary_navigation_has_six_required_items(client):
    html = client.get("/").get_data(as_text=True)
    for label in (
        "Dashboard",
        "Repository Analyzer",
        "AI Code Assistant",
        "PR Studio",
        "Analysis History",
        "Settings",
    ):
        assert f">{label}</a>" in html


def test_history_page_links_history_script_and_controls(client):
    html = client.get("/history").get_data(as_text=True)
    assert "js/history.js" in html
    assert 'id="historyList"' in html
    assert 'data-status="completed"' in html
    assert 'data-status="failed"' in html


def test_static_assets_are_served(client):
    for asset in (
        "/static/css/style.css",
        "/static/css/studio.css",
        "/static/js/api.js",
        "/static/js/markdown.js",
        "/static/js/app.js",
        "/static/js/dashboard.js",
        "/static/js/chat.js",
        "/static/js/pr_studio.js",
        "/static/js/settings.js",
        "/static/js/history.js",
        "/static/js/landing.js",
        "/static/assets/logo.svg",
        "/static/assets/favicon.svg",
    ):
        response = client.get(asset)
        assert response.status_code == 200, asset
        assert response.data


def test_html_pages_are_not_marked_as_api_json(client):
    response = client.get("/")
    assert "application/json" not in response.content_type


def test_security_headers_are_present_on_pages_and_api(client):
    for path in ("/", "/dashboard", "/api/health"):
        response = client.get(path)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        csp = response.headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "cdn.jsdelivr.net" in csp
        assert "connect-src 'self'" in csp


def test_unknown_page_renders_html_404(client):
    response = client.get("/definitely-not-a-page")
    assert response.status_code == 404
    assert response.content_type.startswith("text/html")
    assert "404" in response.get_data(as_text=True)


def test_page_does_not_embed_server_secrets(client):
    html = client.get("/").get_data(as_text=True)
    assert "LLM_API_KEY" not in html
    assert "GITHUB_TOKEN" not in html
    assert "SECRET_KEY" not in html
