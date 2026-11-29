# -*- coding: utf-8 -*-
"""Operator-by-IP hints must never break subscriptions or leak identifiers."""

import pytest

pytest.importorskip("flask")

import netrun_worker.app as worker
from netrun_worker import operator_asn


@pytest.fixture(autouse=True)
def _clear_operator_cache():
    operator_asn.clear_cache()
    yield
    operator_asn.clear_cache()


def test_resolve_operator_matches_asn_and_org():
    def fetcher(ip):
        return {"connection": {"asn": "AS8359", "org": "MTS PJSC"}}

    assert operator_asn.resolve_operator("95.31.1.1", fetcher) == {
        "plmn": "250-01",
        "operator": "mts",
        "asn": "AS8359",
    }


def test_resolve_operator_caches_success():
    calls = []

    def fetcher(ip):
        calls.append(ip)
        return {"connection": {"asn": "AS31133", "org": "MegaFon"}}

    first = operator_asn.resolve_operator("95.31.1.2", fetcher)
    second = operator_asn.resolve_operator("95.31.1.2", fetcher)

    assert first == second
    assert calls == ["95.31.1.2"]


def test_resolve_operator_failure_is_empty_and_cached():
    calls = []

    def fetcher(ip):
        calls.append(ip)
        raise RuntimeError("offline")

    assert operator_asn.resolve_operator("95.31.1.3", fetcher) == {
        "plmn": "",
        "operator": "",
        "asn": "",
    }
    operator_asn.resolve_operator("95.31.1.3", fetcher)
    assert calls == ["95.31.1.3"]


def test_invalid_ip_is_rejected():
    assert operator_asn.resolve_operator("not-an-ip", lambda ip: pytest.fail("must not fetch")) == {
        "plmn": "",
        "operator": "",
        "asn": "",
    }


def test_operator_route_uses_resolver(monkeypatch):
    monkeypatch.setattr(
        worker,
        "resolve_operator",
        lambda ip: {"plmn": "250-99", "operator": "beeline", "asn": "AS28761"},
    )
    response = worker.app.test_client().get("/api/operator?ip=95.31.1.4")
    assert response.status_code == 200
    assert response.get_json()["plmn"] == "250-99"
