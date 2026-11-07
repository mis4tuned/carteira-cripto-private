import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

import github_data_store as store


def test_request_authenticates_with_the_configured_github_token(monkeypatch):
    captured = {}
    monkeypatch.setattr(store, "_token", lambda: "test-token")

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, **kwargs)
        return SimpleNamespace(
            ok=True,
            status_code=200,
            json=lambda: {"ok": True},
        )

    monkeypatch.setattr(store.requests, "request", fake_request)

    assert store._request("GET", "/user") == {"ok": True}
    assert captured["headers"]["Authorization"] == "Bearer test-token"


def _snapshot(files, commit="commit-old", tree="tree-old"):
    return {
        "commit": commit,
        "tree": tree,
        "files": {
            name: {"sha": store._git_blob_sha(content), "content": content}
            for name, content in files.items()
        },
    }


def test_git_blob_sha_matches_git_object_format():
    content = b"transactions\n"
    expected = hashlib.sha1(b"blob 13\0" + content).hexdigest()

    assert store._git_blob_sha(content) == expected


def test_git_blob_sha_normalizes_windows_line_endings():
    assert store._git_blob_sha(b"first\r\nsecond\r\n") == store._git_blob_sha(
        b"first\nsecond\n"
    )


def test_publish_commits_changed_csvs_as_one_tree(tmp_path, monkeypatch):
    baseline = _snapshot({
        "transactions.csv": b"old transactions",
        "stakings.csv": b"old stakings",
    })
    updated = _snapshot({
        "transactions.csv": b"new transactions",
        "stakings.csv": b"old stakings",
    }, commit="commit-new", tree="tree-new")
    (tmp_path / "transactions.csv").write_bytes(b"new transactions")
    (tmp_path / "stakings.csv").write_bytes(b"old stakings")
    monkeypatch.setattr(
        store, "_read_remote_snapshot", lambda: baseline
    )
    calls = []

    def request(method, endpoint, *, payload=None, params=None):
        calls.append((method, endpoint, payload))
        if endpoint == "/git/blobs":
            return {"sha": "blob-new"}
        if endpoint == "/git/trees":
            assert payload["base_tree"] == "tree-old"
            assert [entry["path"] for entry in payload["tree"]] == ["transactions.csv"]
            return {"sha": "tree-created"}
        if endpoint == "/git/commits":
            assert payload["parents"] == ["commit-old"]
            assert payload["tree"] == "tree-created"
            return {"sha": "commit-created"}
        if endpoint == "/git/refs/heads/main":
            return None
        raise AssertionError(f"Unexpected GitHub request: {endpoint}")

    monkeypatch.setattr(store, "_request", request)
    monkeypatch.setattr(
        store,
        "_read_remote_snapshot",
        lambda: baseline if len(calls) == 0 else updated,
    )

    result = store._publish(tmp_path, baseline, baseline)

    assert result["commit"] == "commit-new"
    assert [method for method, _, _ in calls] == [
        "POST", "POST", "POST", "PATCH"
    ]


def test_publish_refuses_to_overwrite_a_concurrent_csv_edit(tmp_path, monkeypatch):
    baseline = _snapshot({
        "transactions.csv": b"old transactions",
        "stakings.csv": b"old stakings",
    })
    remote = _snapshot({
        "transactions.csv": b"cloud edit",
        "stakings.csv": b"old stakings",
    }, commit="commit-cloud", tree="tree-cloud")
    (tmp_path / "transactions.csv").write_bytes(b"pc edit")
    (tmp_path / "stakings.csv").write_bytes(b"old stakings")
    monkeypatch.setattr(store, "_read_remote_snapshot", lambda: remote)
    monkeypatch.setattr(
        store,
        "_request",
        lambda *args, **kwargs: pytest.fail("No Git write is allowed on conflict"),
    )

    with pytest.raises(store.SharedDataError, match="Conflito em transactions.csv"):
        store._publish(tmp_path, baseline, baseline)

    assert (tmp_path / "transactions.csv").read_bytes() == b"pc edit"


def test_remote_update_refreshes_files_before_page_run(tmp_path, monkeypatch):
    baseline = _snapshot({
        "transactions.csv": b"old transactions",
        "stakings.csv": b"old stakings",
    })
    remote = _snapshot({
        "transactions.csv": b"cloud transactions",
        "stakings.csv": b"old stakings",
    }, commit="commit-cloud", tree="tree-cloud")
    (tmp_path / "transactions.csv").write_bytes(b"old transactions")
    (tmp_path / "stakings.csv").write_bytes(b"old stakings")
    monkeypatch.setattr(store, "_BASELINE", baseline)
    monkeypatch.setattr(store, "_read_remote_snapshot", lambda: remote)

    with pytest.raises(store.ReloadRequired):
        store.synchronize_before_render(tmp_path)

    assert (tmp_path / "transactions.csv").read_bytes() == b"cloud transactions"
    assert (tmp_path / "stakings.csv").read_bytes() == b"old stakings"


def test_conflicting_local_and_remote_updates_preserve_local_file(tmp_path, monkeypatch):
    baseline = _snapshot({
        "transactions.csv": b"old transactions",
        "stakings.csv": b"old stakings",
    })
    remote = _snapshot({
        "transactions.csv": b"cloud transactions",
        "stakings.csv": b"old stakings",
    }, commit="commit-cloud", tree="tree-cloud")
    (tmp_path / "transactions.csv").write_bytes(b"pc transactions")
    (tmp_path / "stakings.csv").write_bytes(b"old stakings")
    monkeypatch.setattr(store, "_BASELINE", baseline)
    monkeypatch.setattr(store, "_read_remote_snapshot", lambda: remote)
    monkeypatch.setattr(
        store,
        "_request",
        lambda *args, **kwargs: pytest.fail("No Git write is allowed on conflict"),
    )

    with pytest.raises(store.SharedDataError, match="Conflito de sincronização"):
        store.synchronize_before_render(tmp_path)

    assert (tmp_path / "transactions.csv").read_bytes() == b"pc transactions"
