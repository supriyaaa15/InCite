from copy import deepcopy
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import verify_rollout_mounts as verifier


def app_mounts():
    return {"Mounts": [
        {"Type": "bind", "Source": r"C:\InCite\Uploads", "Destination": "/app/uploads",
         "RW": True, "Propagation": "rprivate", "Mode": "rw"},
        {"Type": "volume", "Name": "incite_chroma_data", "Driver": "local",
         "Source": "/var/lib/docker/volumes/incite_chroma_data/_data",
         "Destination": "/app/chroma_data", "RW": True, "Propagation": "", "Mode": "rw"},
        {"Type": "volume", "Name": "incite_embedding_models", "Driver": "local",
         "Source": "/var/lib/docker/volumes/incite_embedding_models/_data",
         "Destination": "/opt/incite/models", "RW": False, "Propagation": "", "Mode": "ro"},
    ]}


@pytest.mark.parametrize("path", [
    "c:/incite/uploads/",
    "/run/desktop/mnt/host/c/InCite/Uploads",
    "/host_mnt/c/InCite/Uploads",
])
def test_equivalent_bind_paths_and_mount_order(path):
    before = app_mounts()
    after = deepcopy(before)
    after["Mounts"][0]["Source"] = path
    after["Mounts"].reverse()
    assert verifier.mount_differences(before, after) == []


@pytest.mark.parametrize(("index", "field", "value"), [
    (0, "Source", r"C:\InCite\OtherUploads"),
    (0, "Type", "volume"),
    (0, "Propagation", "rshared"),
    (0, "Mode", "rw,z"),
    (1, "Destination", "/app/custom-chroma"),
    (1, "Name", "incite_new_chroma"),
    (1, "Source", "/var/lib/docker/volumes/another/_data"),
    (1, "OptionsDigest", "different-volume-subpath-or-options"),
    (2, "RW", True),
])
def test_genuinely_different_mount_is_rejected(index, field, value):
    before = app_mounts()
    after = deepcopy(before)
    after["Mounts"][index][field] = value
    assert verifier.mount_differences(before, after)


def test_missing_extra_and_duplicate_mounts_are_rejected():
    before = app_mounts()
    after = deepcopy(before)
    after["Mounts"].pop()
    assert verifier.mount_differences(before, after)
    assert verifier.mount_differences(after, before)
    after["Mounts"].append(after["Mounts"][0])
    with pytest.raises(ValueError, match="Duplicate"):
        verifier.mount_differences(before, after)


def test_mismatch_captures_inspection_and_redacted_diagnostics(tmp_path, monkeypatch):
    original = app_mounts()
    baseline = tmp_path / "base.json"
    baseline.write_text(json.dumps({"container": original}))
    output = tmp_path / "candidate.json"
    changed = app_mounts()
    changed["Mounts"][-1]["RW"] = True
    inspection = {
        **changed, "Id": "candidate", "Name": "/scratch", "Image": "sha256:candidate",
        "State": {"Status": "created", "Error": "private-error"},
        "Config": {"Env": ["GROQ_API_KEY=secret-key"]},
        "HostConfig": {"NetworkMode": "none"},
    }

    def fake_run(command, **options):
        if command[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout=json.dumps([inspection]))
        assert command[1] == "logs"
        return SimpleNamespace(returncode=0, stdout='{"event":"health_check_failed","secret":"secret-log"}',
                               stderr="private-traceback")

    monkeypatch.setattr(verifier.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["verifier", "candidate", str(output), "--baseline", str(baseline)])
    assert verifier.main() == 1
    saved = output.read_text()
    assert "secret-key" not in saved and "secret-log" not in saved and "private-" not in saved
    evidence = json.loads(saved)
    assert evidence["container"]["State"]["Status"] == "created"
    assert evidence["diagnostics"]["events"] == [{"event": "health_check_failed"}]
    assert evidence["differences"] == ["/opt/incite/models: RW changed"]
