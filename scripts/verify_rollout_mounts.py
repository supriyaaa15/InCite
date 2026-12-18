"""Verify Docker mount identity and keep private, redacted pre-rollback evidence."""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import subprocess
import sys


_DESKTOP_DRIVE = re.compile(r"^/(?:run/desktop/mnt/host|host_mnt)/([a-z])/(.*)$", re.I)
_EVENTS = {
    "application_started", "application_stopping", "embedding_snapshot_unavailable",
    "health_check_failed", "request_completed", "request_exception",
}


def _host_bind(path):
    match = _DESKTOP_DRIVE.fullmatch(path)
    if match:
        return f"{match[1]}:/{match[2]}"
    if path.startswith("\\\\?\\") and re.match(r"^[A-Za-z]:[\\/]", path[4:]):
        return path[4:]
    return path


def same_bind_source(left, right):
    left, right = _host_bind(left), _host_bind(right)
    windows = all(re.match(r"^[A-Za-z]:[\\/]", path) for path in (left, right))
    if not windows and not all(path.startswith("/") for path in (left, right)):
        return False
    if windows == (os.name == "nt"):
        try:
            return os.path.samefile(left, right)
        except OSError:
            pass
    if windows and all(".." not in re.split(r"[\\/]", path) for path in (left, right)):
        return ntpath.normcase(ntpath.normpath(left)) == ntpath.normcase(ntpath.normpath(right))
    return left == right and ".." not in left.split("/")


def _mounts(snapshot):
    mounts = {}
    for mount in snapshot["Mounts"]:
        target = mount["Destination"]
        if target in mounts:
            raise ValueError("Duplicate mount destination")
        mounts[target] = mount
    return mounts


def _mode(mount):
    return set(filter(None, (mount.get("Mode") or "").split(","))) - {"rw", "ro"}


def mount_differences(before, after):
    expected, actual = _mounts(before), _mounts(after)
    if expected.keys() != actual.keys():
        return ["missing or unexpected mount destinations"]
    differences = []
    for target, old in expected.items():
        new = actual[target]
        for field in ("Type", "Name", "Driver", "RW", "Propagation", "OptionsDigest"):
            if old.get(field) != new.get(field):
                differences.append(f"{target}: {field} changed")
        if _mode(old) != _mode(new):
            differences.append(f"{target}: mount mode changed")
        if old["Type"] == new["Type"] == "bind":
            same_source = same_bind_source(old["Source"], new["Source"])
        else:
            same_source = old["Source"] == new["Source"]
        if not same_source:
            differences.append(f"{target}: source changed")
    return differences


def _docker(*args):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", timeout=30)
    if result.returncode:
        raise RuntimeError(f"docker {args[0]} failed with exit status {result.returncode}")
    return result.stdout


def snapshot(container):
    info, = json.loads(_docker("inspect", "--type", "container", "--", container))
    host = info["HostConfig"]
    binds = {item["Target"]: item for item in host.get("Mounts") or []}
    mounts = []
    for mount in info["Mounts"]:
        record = {field: mount.get(field) for field in (
            "Type", "Name", "Driver", "Source", "Destination", "RW", "Mode", "Propagation",
        )}
        options = {
            key: value for key, value in binds.get(mount["Destination"], {}).items()
            if key not in {"Type", "Target", "Source", "ReadOnly"} and value
        }
        if options:
            record["OptionsDigest"] = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()
        mounts.append(record)
    state = info["State"]
    descriptor = info.get("ImageManifestDescriptor") or {}
    return {
        "Id": info["Id"], "Name": info["Name"], "Image": info["Image"],
        "ImageManifestDigest": descriptor.get("digest"),
        "State": {field: state.get(field) for field in (
            "Status", "Running", "ExitCode", "OOMKilled", "StartedAt", "FinishedAt",
        )},
        "Health": (state.get("Health") or {}).get("Status"),
        "Mounts": mounts, "NetworkMode": host.get("NetworkMode"),
    }


def _diagnostics(container):
    try:
        # Application events can be on either stream. Do not store raw log lines.
        result = subprocess.run(
            ["docker", "logs", "--tail", "120", container], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "events": []}
    events = []
    for line in (result.stdout + "\n" + result.stderr).splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        name = data.get("event") if isinstance(data, dict) else None
        if not isinstance(name, str) or name not in _EVENTS:
            continue
        event = {"event": name}
        for field in ("status", "elapsed_ms"):
            if type(data.get(field)) in (int, float):
                event[field] = data[field]
        request_id = data.get("request_id")
        if isinstance(request_id, str) and re.fullmatch(r"[0-9a-f]{32}", request_id):
            event["request_id"] = request_id
        events.append(event)
    return {"available": result.returncode == 0, "events": events}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("output", type=Path, help="New JSON file in the access-restricted recovery directory")
    parser.add_argument("--baseline", type=Path, help="Evidence captured for the original container")
    parser.add_argument("--image", help="Required immutable image ID")
    parser.add_argument("--uploads", type=Path, help="Intended existing host uploads directory")
    args = parser.parse_args()
    try:
        evidence = snapshot(args.container)
        before = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
        try:
            differences = mount_differences(before["container"], evidence) if before else []
            if args.uploads:
                uploads = _mounts(evidence).get("/app/uploads")
                if (not args.uploads.is_dir() or uploads is None or uploads["Type"] != "bind"
                        or not same_bind_source(str(args.uploads.resolve()), uploads["Source"])):
                    differences.append("/app/uploads: intended existing bind not verified")
        except (KeyError, ValueError):
            differences = ["invalid mount metadata"]
        if args.image and evidence["Image"] != args.image:
            differences.append("image ID changed")
        with args.output.open("x", encoding="utf-8") as file:
            json.dump({"container": evidence, "diagnostics": _diagnostics(evidence["Id"]),
                       "differences": differences}, file, indent=2)
        for difference in differences:
            print(difference, file=sys.stderr)
        return int(bool(differences))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired):
        print("The rollout evidence could not be captured or validated.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
