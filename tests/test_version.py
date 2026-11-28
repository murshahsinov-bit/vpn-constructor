import netrun_worker.app as worker


def test_version_endpoint_publishes_ota_metadata():
    response = worker.app.test_client().get("/api/version")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["version_name"] == "1.1.0"
    assert payload["version_code"] == 3
    assert payload["apk_url"] == "https://vpn-auth.de1.netrun.io/download"
    assert payload["apk_url"].endswith("/download")
    assert payload["notes"]


def test_version_endpoint_honors_environment(monkeypatch):
    monkeypatch.setattr(worker, "APP_VERSION_CODE", 7)
    monkeypatch.setattr(worker, "APP_VERSION_NAME", "1.2.0")
    monkeypatch.setattr(worker, "APK_DIRECT_URL", "https://example.invalid/app.apk")

    payload = worker.app.test_client().get("/api/version").get_json()

    assert payload["version_code"] == 7
    assert payload["version_name"] == "1.2.0"
    assert payload["apk_url"] == "https://example.invalid/app.apk"
