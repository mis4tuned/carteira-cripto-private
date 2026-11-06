"""Monitor changes to a shared CSV and refresh the current Streamlit page."""

import os

import streamlit as st


def _signature(path):
    try:
        file_stat = os.stat(path)
    except FileNotFoundError:
        return None
    return file_stat.st_size, file_stat.st_mtime_ns


def _files_signature(paths):
    return tuple((path, _signature(path)) for path in paths)


def _check_for_change(state, signature, key):
    signature_key = f"_csv_sync_signature_{key}"
    candidate_key = f"_csv_sync_candidate_{key}"

    if signature_key not in state:
        state[signature_key] = signature
        return False

    if signature == state[signature_key]:
        state.pop(candidate_key, None)
        return False

    if signature == state.get(candidate_key):
        state[signature_key] = signature
        state.pop(candidate_key, None)
        return True

    state[candidate_key] = signature
    return False


@st.fragment(run_every=2.0)
def _monitor_files_and_refresh(paths, key):
    signature = _files_signature(paths)
    if _check_for_change(st.session_state, signature, f"refresh_{key}"):
        st.rerun(scope="app")


@st.fragment(run_every=1.0)
def _monitor_csv(path, key):
    if _check_for_change(st.session_state, _signature(path), key):
        st.session_state[f"_csv_sync_pending_{key}"] = True

    if st.session_state.get(f"_csv_sync_pending_{key}", False):
        st.info(
            "O arquivo de transações mudou em outro app. "
            "Os dados serão relidos na próxima ação; termine ou salve o que estiver preenchendo."
        )


def monitor_csv(path, key):
    """Notify about external changes without interrupting the current form."""
    _monitor_csv(path, key)


def refresh_on_csv_change(paths, key):
    """Rerun a read-only page after shared CSV files change and stabilize."""
    _monitor_files_and_refresh(tuple(os.fspath(path) for path in paths), key)


def mark_csv_synced(path, key):
    """Record a read/write handled by this page and clear its stale notice."""
    state = st.session_state
    state[f"_csv_sync_signature_{key}"] = _signature(path)
    state.pop(f"_csv_sync_candidate_{key}", None)
    state.pop(f"_csv_sync_pending_{key}", None)
