import json
from pathlib import Path
import pytest

from scripts.build_free_snapshot import build_snapshot


def _vless(i: int) -> str:
    host = f"1.2.3.{i}"
    return (
        f"vless://11111111-1111-1111-1111-{i:012d}@{host}:443"
        f"?type=tcp&security=reality&flow=xtls-rprx-vision&sni=example.com&pbk=test&fp=chrome#Node{i}"
    )


def test_build_snapshot_refuses_when_less_than_30(tmp_path: Path):
    links = [_vless(i) for i in range(1, 20)]  # 19 nodes
    with pytest.raises(RuntimeError):
        build_snapshot(
            sources=[{"name": "test", "url": "https://example.invalid/list.txt"}],
            fetcher=lambda _s: list(links),
            prober=lambda _l: 100.0,
            output_dir=tmp_path,
            top_limit=450,
        )
    assert not (tmp_path / "free_snapshot.json").exists()


def test_build_snapshot_writes_when_20_or_more(tmp_path: Path):
    links = [_vless(i) for i in range(1, 21)]  # 20 nodes
    snapshot = build_snapshot(
        sources=[{"name": "test", "url": "https://example.invalid/list.txt"}],
        fetcher=lambda _s: list(links),
        prober=lambda _l: 100.0,
        output_dir=tmp_path,
        top_limit=450,
    )
    assert snapshot["count"] == 20
    assert (tmp_path / "free_snapshot.json").exists()
