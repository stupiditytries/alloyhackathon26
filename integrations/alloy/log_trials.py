# /// script
# requires-python = "==3.12.*"
# dependencies = ["alloy-sdk==0.1.5", "mcap==1.7.0"]
# ///
"""Record v1 course trial summaries as MCAP and optionally upload to Alloy Storage."""
import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path

from mcap.writer import Writer

SCHEMA = {"type": "object", "properties": {
    "id": {"type": "string"}, "route": {"enum": ["beam", "walkway", "offset"]},
    "surface": {"enum": ["dry", "wet"]}, "wind": {"enum": ["calm", "gusty"]},
    "finished": {"type": "boolean"}, "time_s": {"type": "number", "minimum": 0},
    "fail_point": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
}}


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate(bundle):
    if not isinstance(bundle, dict) or bundle.get("version") != 1:
        raise ValueError("Expected a v1 trial bundle")
    if not isinstance(bundle.get("source"), str) or not bundle["source"].strip():
        raise ValueError("Provide the run source")
    if not isinstance(bundle.get("runs"), list) or not bundle["runs"]:
        raise ValueError("Provide at least one run")
    seen = set()
    for run in bundle["runs"]:
        if not isinstance(run, dict):
            raise ValueError("Each run must be an object")
        identity = run.get("id")
        if not isinstance(identity, str) or not identity.strip() or identity in seen:
            raise ValueError("Each run needs a unique text id")
        seen.add(identity)
        for key in ("route", "surface", "wind"):
            if run.get(key) not in SCHEMA["properties"][key]["enum"]:
                raise ValueError(f"{identity}: invalid {key}")
        if type(run.get("finished")) is not bool or not number(run.get("time_s")) or run["time_s"] < 0:
            raise ValueError(f"{identity}: invalid finish flag or elapsed time")
        point = run.get("fail_point")
        if point is not None and (not number(point) or not 0 <= point <= 1 or run["finished"]):
            raise ValueError(f"{identity}: invalid fail_point")
        stamp = run.get("unix_time_ns", 0)
        if type(stamp) is not int or not 0 <= stamp < 2**64:
            raise ValueError(f"{identity}: invalid unix_time_ns")
    json.dumps(bundle, allow_nan=False)


def record(run, source, root):
    metadata = {"source": source, "trial": run, "clock": "unix" if "unix_time_ns" in run else "unspecified"}
    encoded = json.dumps(metadata, sort_keys=True, allow_nan=False).encode()
    folder = root / hashlib.sha256(encoded).hexdigest()
    if folder.is_dir():
        return folder
    with tempfile.TemporaryDirectory(dir=root) as staging:
        pending = Path(staging) / "run"
        pending.mkdir()
        (pending / "metadata.json").write_bytes(encoded)
        with (pending / "trial.mcap").open("wb") as stream:
            writer = Writer(stream)
            writer.start()
            schema = writer.register_schema("CourseTrial", "jsonschema", json.dumps(SCHEMA).encode())
            channel = writer.register_channel("/course/trial_result", "json", schema)
            stamp = run.get("unix_time_ns", 0)
            writer.add_message(channel, stamp, json.dumps(run).encode(), stamp)
            writer.finish()
        try:
            pending.rename(folder)
        except OSError:
            if not folder.is_dir():
                raise
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--upload", action="store_true")
    args = parser.parse_args()
    bundle = json.loads(args.bundle.read_text())
    validate(bundle)
    args.output.mkdir(parents=True, exist_ok=True)
    folders = [record(run, bundle["source"], args.output) for run in bundle["runs"]]
    print(f"Recorded {len(folders)} trials in {args.output}", flush=True)
    if args.upload:
        from alloy import storage
        with storage.connect() as store:
            for folder in folders:
                remote = f"oss2/trials/{folder.name}"
                # Resume a partial transfer, sending metadata before the recording.
                keys = {item.key for item in store.list_files(path=remote, recursive=True)}
                for filename in ("metadata.json", "trial.mcap"):
                    if f"uploads/sdk-uploads/{remote}/{filename}" not in keys:
                        store.upload_file(str(folder / filename), path=remote, overwrite=False)
                print(f"uploads/sdk-uploads/{remote}/", flush=True)


if __name__ == "__main__":
    main()
