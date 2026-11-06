"""Create and restore snapshots of the app source files."""

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

import streamlit as st


def _backup_root(base_dir, scope=None):
    root = Path(base_dir).resolve()
    if scope is None:
        return root / "backups"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", scope):
        raise ValueError("Backup scope must contain only letters, numbers, '_' or '-'.")
    return root / "backups" / scope


def _resolve_files(base_dir, files):
    root = Path(base_dir).resolve()
    resolved = []
    for relative in files:
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Backup path is outside the application folder: {relative}")
        resolved.append((relative, path))
    return root, resolved


def create_system_backup(base_dir, files, folders=(), notes="", scope=None):
    root, resolved_files = _resolve_files(base_dir, files)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = _backup_root(root, scope) / f"sistema_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)

    try:
        for relative, source in resolved_files:
            if source.is_file():
                destination = backup_dir / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

        for relative in folders:
            source = (root / relative).resolve()
            if not source.is_relative_to(root):
                raise ValueError(f"Backup path is outside the application folder: {relative}")
            if source.is_dir():
                shutil.copytree(source, backup_dir / relative, dirs_exist_ok=True)

        info = {
            "tipo": "sistema",
            "escopo": scope,
            "timestamp": stamp,
            "observacao": notes,
        }
        (backup_dir / "backup_info.json").write_text(
            json.dumps(info, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise

    return stamp, str(backup_dir)


def list_system_backups(base_dir, scope=None):
    backup_root = _backup_root(base_dir, scope)
    if not backup_root.is_dir():
        return []

    backups = []
    for directory in sorted(backup_root.glob("sistema_*"), reverse=True):
        info_path = directory / "backup_info.json"
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
            stamp = info.get("timestamp", "")
            try:
                moment = datetime.strptime(stamp, "%Y%m%d_%H%M%S_%f")
            except ValueError:
                moment = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
        except (OSError, ValueError, json.JSONDecodeError):
            continue

        label = moment.strftime("%d/%m/%Y %H:%M:%S")
        notes = info.get("observacao", "")
        if notes:
            label += f" — {notes}"
        backups.append((str(directory), label, stamp, notes))
    return backups


def restore_system_backup(base_dir, backup_path, files, folders=(), scope=None):
    root = Path(base_dir).resolve()
    source = Path(backup_path).resolve()
    backup_root = _backup_root(root, scope).resolve()
    if source.parent != backup_root or not source.is_dir():
        raise ValueError("Selected system backup is not inside this app's backup folder.")

    _, resolved_files = _resolve_files(root, files)
    resolved_folders = []
    for relative in folders:
        destination = (root / relative).resolve()
        backup_folder = (source / relative).resolve()
        if not destination.is_relative_to(root) or not backup_folder.is_relative_to(source):
            raise ValueError(f"Backup path is outside the application folder: {relative}")
        resolved_folders.append((destination, backup_folder))

    for relative, destination in resolved_files:
        backup_file = source / relative
        if backup_file.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, destination)

    for destination, backup_folder in resolved_folders:
        if backup_folder.is_dir():
            if destination.exists():
                shutil.rmtree(destination)
            shutil.copytree(backup_folder, destination)


@st.fragment
def render_system_backup_ui(
    base_dir, files, folders=(), key="system_backup", scope=None
):
    title = (
        "🖥️ Backup e restauração deste app"
        if scope
        else "🖥️ Backup e restauração do sistema"
    )
    with st.expander(title, expanded=False):
        notes = st.text_input(
            "Observação (opcional)",
            key=f"{key}_notes",
            placeholder="Ex.: antes de atualizar o app",
        )
        create_label = "Criar backup deste app" if scope else "Criar backup do sistema"
        if st.button(create_label, key=f"{key}_create"):
            stamp, _ = create_system_backup(
                base_dir, files, folders, notes, scope=scope
            )
            st.success(f"Backup criado: {stamp}")

        backups = list_system_backups(base_dir, scope=scope)
        if not backups:
            st.caption("Nenhum backup do sistema disponível.")
            return

        selected = st.selectbox(
            "Backup para restaurar",
            backups,
            format_func=lambda item: item[1],
            key=f"{key}_restore_select",
        )
        restore_label = "Restaurar app selecionado" if scope else "Restaurar sistema selecionado"
        if st.button(
            restore_label,
            key=f"{key}_restore",
        ):
            restore_system_backup(base_dir, selected[0], files, folders, scope=scope)
            st.warning(
                "App restaurado. Reinicie-o para carregar os arquivos restaurados."
                if scope
                else "Sistema restaurado. Reinicie os apps para carregar os arquivos restaurados."
            )
