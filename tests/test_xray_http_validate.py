import json

from scripts import xray_http_validate as validator


def _fake_runner(results, returncode=0):
    def run(cmd, **kwargs):
        output = None
        if "-o" in cmd:
            output = cmd[cmd.index("-o") + 1]
        if output is not None:
            with open(output, "w", encoding="utf-8") as handle:
                json.dump(results, handle)
        return type("Proc", (), {
            "returncode": returncode,
            "stdout": "",
            "stderr": "",
        })()

    return run


def test_parse_results_keeps_snapshot_order():
    links = ["vless://a", "vless://b", "vless://c"]
    raw = {
        "results": [
            {"link": links[2], "status": "passed"},
            {"link": links[0], "status": "semi-passed"},
            {"link": links[1], "status": "failed"},
        ]
    }

    assert validator.parse_results(raw, links) == [links[0], links[2]]


def test_run_validation_filters_with_fake_runner():
    links = ["vless://a", "vless://b", "vless://c"]
    results = {"results": [{"configLink": links[1], "status": "passed"}]}

    filtered, ok = validator.run_validation(
        links,
        binary="xray-knife",
        runner=_fake_runner(results),
    )

    assert ok is True
    assert filtered == [links[1]]


def test_run_validation_falls_back_without_binary(monkeypatch):
    monkeypatch.delenv("XRAY_KNIFE_BIN", raising=False)
    monkeypatch.setattr(validator.shutil, "which", lambda name: None)
    links = ["vless://a", "vless://b"]

    assert validator.run_validation(links, binary=None) == (links, False)


def test_run_validation_keeps_links_when_no_node_passed():
    links = ["vless://a", "vless://b"]
    results = {"results": [{"link": link, "status": "failed"} for link in links]}

    filtered, ok = validator.run_validation(
        links,
        binary="xray-knife",
        runner=_fake_runner(results, returncode=3),
    )

    assert ok is True
    assert filtered == links


def test_main_rewrites_outputs_for_passed_links(monkeypatch, tmp_path):
    snapshot = tmp_path / "free_snapshot.json"
    snapshot.write_text(
        json.dumps({"updated_at": "2026-11-29T00:00:00Z", "links": ["a", "b"]}),
        encoding="utf-8",
    )
    calls = []

    def fake_validation(*args, **kwargs):
        return ["b"], True

    def fake_write(links, output_dir, **kwargs):
        calls.append((list(links), output_dir, kwargs))

    monkeypatch.setattr(validator, "run_validation", fake_validation)
    monkeypatch.setattr(validator, "write_outputs", fake_write)

    assert validator.main([str(snapshot), "--binary", "xray-knife"]) == 0
    assert len(calls) == 1
    links, output_dir, kwargs = calls[0]
    assert links == ["b"]
    assert output_dir == snapshot.parent
    # Validator must refresh updated_at (never preserve stale snapshot timestamp).
    assert kwargs["updated_at"] != "2026-11-29T00:00:00Z"
    assert kwargs["updated_at"].endswith("Z")
    assert kwargs["status"] is None
