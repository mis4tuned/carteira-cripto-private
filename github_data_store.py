"""Shared CSV storage backed by the private GitHub repository."""

import base64
import hashlib
import threading
from pathlib import Path

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


OWNER = "mis4tuned"
REPOSITORY = "carteira-cripto-private"
BRANCH = "main"
DATA_FILES = ("transactions.csv", "stakings.csv")
API_ROOT = f"https://api.github.com/repos/{OWNER}/{REPOSITORY}"
_LOCK = threading.RLock()
_BASELINE = None


class SharedDataError(RuntimeError):
    """Raised when shared data cannot be read or safely updated."""


class ReloadRequired(SharedDataError):
    """Raised when another device updated the shared data."""


def _token():
    try:
        token = st.secrets["github"]["token"]
    except (
        KeyError,
        FileNotFoundError,
        AttributeError,
        StreamlitSecretNotFoundError,
    ) as error:
        raise SharedDataError(
            "Configure [github].token nos Secrets do novo app Streamlit "
            "com acesso de leitura e gravação a Contents do repositório privado."
        ) from error
    if not isinstance(token, str) or not token.strip():
        raise SharedDataError("O Secret github.token está vazio ou inválido.")
    return token.strip()


def _request(method, endpoint, *, params=None, payload=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {_token()}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        response = requests.request(
            method,
            f"{API_ROOT}{endpoint}",
            headers=headers,
            params=params,
            json=payload,
            timeout=20,
        )
    except requests.RequestException as error:
        raise SharedDataError(
            f"Falha de comunicação com o GitHub: {error}"
        ) from error
    if not response.ok:
        detail = ""
        try:
            detail = response.json().get("message", "")
        except ValueError:
            pass
        raise SharedDataError(
            f"GitHub respondeu HTTP {response.status_code}"
            + (f": {detail}" if detail else ".")
        )
    if response.status_code == 204:
        return None
    try:
        return response.json()
    except ValueError as error:
        raise SharedDataError("O GitHub retornou uma resposta inválida.") from error


def _git_blob_sha(content):
    content = content.replace(b"\r\n", b"\n")
    return hashlib.sha1(
        b"blob " + str(len(content)).encode("ascii") + b"\0" + content
    ).hexdigest()


def _read_remote_snapshot():
    ref = _request("GET", f"/git/ref/heads/{BRANCH}")
    commit_sha = ref["object"]["sha"]
    commit = _request("GET", f"/git/commits/{commit_sha}")
    files = {}
    for name in DATA_FILES:
        record = _request(
            "GET",
            f"/contents/{name}",
            params={"ref": commit_sha},
        )
        try:
            content = base64.b64decode(record["content"], validate=False)
        except (KeyError, ValueError, TypeError) as error:
            raise SharedDataError(
                f"Não foi possível decodificar {name} no GitHub."
            ) from error
        files[name] = {"sha": record["sha"], "content": content}
    return {
        "commit": commit_sha,
        "tree": commit["tree"]["sha"],
        "files": files,
    }


def _local_content(root, name):
    path = Path(root) / name
    try:
        return path.read_bytes()
    except OSError as error:
        raise SharedDataError(f"Não foi possível ler {name}: {error}") from error


def _write_local_snapshot(root, snapshot):
    for name, record in snapshot["files"].items():
        path = Path(root) / name
        temporary = path.with_suffix(path.suffix + ".cloud-syncing")
        try:
            temporary.write_bytes(record["content"])
            temporary.replace(path)
        except OSError as error:
            raise SharedDataError(
                f"Não foi possível atualizar {name} com a versão compartilhada: {error}"
            ) from error


def _publish(root, baseline, snapshot):
    changed = {}
    for name in DATA_FILES:
        content = _local_content(root, name)
        if _git_blob_sha(content) != baseline["files"][name]["sha"]:
            changed[name] = content
    latest = _read_remote_snapshot()
    for name in DATA_FILES:
        if latest["files"][name]["sha"] != baseline["files"][name]["sha"]:
            if latest["files"][name]["content"] == _local_content(root, name):
                continue
            raise SharedDataError(
                f"Conflito em {name}: o arquivo mudou em outro dispositivo. "
                "Nada foi enviado; recarregue os dados e confira as operações."
            )

    changed = {
        name: content
        for name, content in changed.items()
        if latest["files"][name]["sha"] != _git_blob_sha(content)
    }
    if not changed:
        return latest

    blobs = []
    for name, content in changed.items():
        blob = _request(
            "POST",
            "/git/blobs",
            payload={
                "content": base64.b64encode(content).decode("ascii"),
                "encoding": "base64",
            },
        )
        blobs.append(
            {"path": name, "mode": "100644", "type": "blob", "sha": blob["sha"]}
        )
    tree = _request(
        "POST",
        "/git/trees",
        payload={"base_tree": latest["tree"], "tree": blobs},
    )
    commit = _request(
        "POST",
        "/git/commits",
        payload={
            "message": (
                "Atualizando dados da carteira pela nuvem\n\n"
                "Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>"
            ),
            "tree": tree["sha"],
            "parents": [latest["commit"]],
        },
    )
    _request(
        "PATCH",
        f"/git/refs/heads/{BRANCH}",
        payload={"sha": commit["sha"], "force": False},
    )
    return _read_remote_snapshot()


def synchronize_before_render(root):
    """Pull safe remote changes and publish any local changes left by a prior run."""
    global _BASELINE
    with _LOCK:
        remote = _read_remote_snapshot()
        if _BASELINE is None:
            _write_local_snapshot(root, remote)
            _BASELINE = remote
            return

        local = {name: _local_content(root, name) for name in DATA_FILES}
        local_changed = {
            name: _git_blob_sha(local[name]) != _BASELINE["files"][name]["sha"]
            for name in DATA_FILES
        }
        remote_changed = {
            name: remote["files"][name]["sha"] != _BASELINE["files"][name]["sha"]
            for name in DATA_FILES
        }

        conflicts = [
            name for name in DATA_FILES
            if local_changed[name]
            and remote_changed[name]
            and local[name] != remote["files"][name]["content"]
        ]
        if conflicts:
            raise SharedDataError(
                "Conflito de sincronização em "
                + ", ".join(conflicts)
                + ". Nenhuma versão foi sobrescrita; preserve uma cópia e reconcilie os dados."
            )

        if any(remote_changed.values()):
            for name in DATA_FILES:
                if remote_changed[name] and not local_changed[name]:
                    _write_local_snapshot(
                        root,
                        {
                            "files": {
                                name: remote["files"][name],
                            }
                        },
                    )
            _BASELINE = (
                _publish(root, _BASELINE, remote)
                if any(local_changed.values())
                else remote
            )
            raise ReloadRequired(
                "Os dados foram atualizados por outro dispositivo. "
                "A página será recarregada antes de permitir novas alterações."
            )
        elif any(local_changed.values()):
            _BASELINE = _publish(root, _BASELINE, remote)
            raise ReloadRequired(
                "Uma alteração pendente foi sincronizada. "
                "A página será recarregada com a versão compartilhada."
            )
        else:
            _BASELINE = remote


def publish_after_render(root):
    """Commit this page run's CSV changes as one atomic Git commit."""
    global _BASELINE
    with _LOCK:
        if _BASELINE is None:
            raise SharedDataError("A sincronização inicial dos dados não foi concluída.")
        changed = any(
            _git_blob_sha(_local_content(root, name))
            != _BASELINE["files"][name]["sha"]
            for name in DATA_FILES
        )
        if changed:
            _BASELINE = _publish(root, _BASELINE, _BASELINE)
