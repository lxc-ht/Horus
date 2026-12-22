import os
import signal
import sqlite3
import stat
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest

from harness import api, vault
from harness.detect import RegexDetector


posix_only = pytest.mark.skipif(os.name == "nt", reason="Signale und Dateirechte gibt es unter Windows so nicht")
windows_only = pytest.mark.skipif(os.name != "nt", reason="nur Windows")


def _session_ids():
    with vault.closing(vault._connect()) as conn:
        return {row[0] for row in conn.execute("SELECT id FROM sessions")}


@pytest.mark.parametrize("new_analysis", [True, False])
def test_expired_sessions_are_deleted_from_database_and_memory(monkeypatch, new_analysis):
    old = api.analyze("Kontakt: erika.musterfrau@example.org")
    release = api.release(old.session_id)
    real_now = vault._now()
    monkeypatch.setattr(vault, "_now", lambda: real_now + vault.SESSION_TTL + timedelta(minutes=1))

    new = api.analyze("Neuer Fall.") if new_analysis else None

    with pytest.raises(KeyError, match=api.UNKNOWN_SESSION):
        api.get(old.session_id)
    with pytest.raises(api.ReleaseMismatchError):
        api.send(release)
    assert old.session_id not in api._sessions
    assert vault.mappings(old.session_id) == []
    assert _session_ids() == ({new.session_id} if new else set())

def test_forget_can_be_retried_after_database_failure(monkeypatch):
    result = api.analyze("Kontakt: erika.musterfrau@example.org")

    def fail_to_delete(_):
        raise sqlite3.OperationalError("Datenbank vorübergehend gesperrt")

    with monkeypatch.context() as patch:
        patch.setattr(vault, "delete_sessions", fail_to_delete)
        with pytest.raises(sqlite3.OperationalError):
            api.forget(result.session_id)

    assert api.get(result.session_id) == result
    api.forget(result.session_id)
    assert vault.mappings(result.session_id) == []
    with pytest.raises(KeyError, match=api.UNKNOWN_SESSION):
        api.get(result.session_id)



def test_recent_sessions_stay():
    first = vault.create_session()
    second = vault.create_session()
    assert _session_ids() == {first, second}


def test_delete_sessions_removes_mapping():
    keep = vault.create_session()
    gone = vault.create_session()
    vault.placeholder_for(keep, "Anna Berg", "PERSON")
    vault.placeholder_for(gone, "Max Müller", "PERSON")
    vault.delete_sessions([gone])
    assert _session_ids() == {keep}
    assert vault.mappings(gone) == []
    assert len(vault.mappings(keep)) == 1


def test_kennung_is_masked_and_restored():
    api.set_detectors([RegexDetector()])
    result = api.analyze("Steuer-ID 12 345 678 901 prüfen.")
    assert "12 345 678 901" not in result.masked_text
    placeholder = result.replacements[0].placeholder
    assert placeholder == "[KENNUNG_1]"
    assert api.restore(result.session_id, f"Die {placeholder} stimmt.").text == "Die 12 345 678 901 stimmt."


@posix_only
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_signal_deletes_mapping(tmp_path, name):
    db = tmp_path / "signal.sqlite"
    script = (
        "import os, signal\n"
        "from harness import api\n"
        "from harness.detect import RegexDetector\n"
        "api.set_detectors([RegexDetector()])\n"
        "api.analyze('Frau Muster, Tel. 0171 2398841')\n"
        f"os.kill(os.getpid(), signal.{name})\n"
    )
    done = subprocess.run([sys.executable, "-c", script], env={**os.environ, "HARNESS_DB": str(db)}, timeout=60)
    assert done.returncode == 128 + getattr(signal, name)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM mappings").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0


@windows_only
def test_closing_console_window_deletes_mapping(tmp_path):
    db = tmp_path / "fenster.sqlite"
    ready = tmp_path / "bereit"
    script = (
        "import os, pathlib, sys, time\n"
        "from harness import api\n"
        "from harness.detect import RegexDetector\n"
        "api.set_detectors([RegexDetector()])\n"
        "api.analyze('Frau Muster, Tel. 0171 2398841')\n"
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n"
    )
    # WM_CLOSE an das Konsolenfenster ist dasselbe wie ein Klick auf das X.
    close = (
        "import ctypes, sys\n"
        "k, u = ctypes.windll.kernel32, ctypes.windll.user32\n"
        "k.GetConsoleWindow.restype = ctypes.c_void_p\n"
        "k.FreeConsole()\n"
        "assert k.AttachConsole(int(sys.argv[1]))\n"
        "name = ctypes.create_unicode_buffer(99)\n"
        "u.GetClassNameW(ctypes.c_void_p(k.GetConsoleWindow()), name, 99)\n"
        "assert name.value == 'ConsoleWindowClass', name.value\n"
        "assert u.PostMessageW(ctypes.c_void_p(k.GetConsoleWindow()), 0x0010, 0, 0)\n"
    )
    # conhost ausdrücklich starten: Im Windows Terminal hat die Konsole kein eigenes Fenster zum Schließen.
    process = subprocess.Popen(
        ["conhost.exe", sys.executable, "-c", script, str(ready)],
        env={**os.environ, "HARNESS_DB": str(db)},
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    try:
        deadline = time.monotonic() + 60
        while not (ready.exists() and ready.read_text()):
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.1)
        with vault.closing(sqlite3.connect(db)) as conn:
            assert conn.execute("SELECT count(*) FROM mappings").fetchone()[0] > 0
        subprocess.run([sys.executable, "-c", close, ready.read_text()], check=True, timeout=30)
        process.wait(timeout=30)
    finally:
        process.kill()
    with vault.closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT count(*) FROM mappings").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0


@windows_only
def test_windows_database_is_in_private_user_folder(monkeypatch):
    monkeypatch.delenv("HARNESS_DB")
    assert vault.db_path() == Path(os.environ["LOCALAPPDATA"]) / "Horus" / "vault.sqlite"


def test_partial_overlap_warns():
    api.set_detectors([RegexDetector()])
    result = api.analyze("Kontakt Max Muster Haus.")
    result = api.add_manual(result.session_id, "Max Muster", "PERSON")
    assert result.warnings == []
    result = api.add_manual(result.session_id, "Muster Haus", "FIRMA")
    assert "Haus" in result.masked_text
    assert any("Muster Haus" in w and "nicht vollständig" in w for w in result.warnings)


def test_term_inside_existing_mask_does_not_warn():
    api.set_detectors([RegexDetector()])
    result = api.analyze("Kontakt Max Muster Haus.")
    result = api.add_manual(result.session_id, "Max Muster", "PERSON")
    result = api.add_manual(result.session_id, "Max", "PERSON")
    assert not any("nicht vollständig" in w for w in result.warnings)


@posix_only
def test_database_is_readable_only_by_owner():
    vault.create_session()
    assert stat.S_IMODE(vault.db_path().stat().st_mode) == 0o600


@posix_only
def test_existing_database_with_open_rights_is_tightened():
    vault.create_session()
    vault.db_path().chmod(0o644)
    vault.create_session()
    assert stat.S_IMODE(vault.db_path().stat().st_mode) == 0o600
