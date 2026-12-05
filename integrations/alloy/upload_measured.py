# /// script
# requires-python = "==3.12.*"
# dependencies = ["alloy-sdk==0.1.5", "mcap==1.7.0"]
# ///
"""Sync finalized measured pilot bundles from the runner's index to Alloy."""
import argparse
import io
import json
import tempfile
from pathlib import Path

from mcap.writer import Writer
from mcap.reader import make_reader


def encode(folder, run):
    buf = io.BytesIO()
    writer = Writer(buf)
    writer.start()
    channels = [('body', 'trajectory', 'frames', 'elapsed_s'), ('events', 'events', 'events', 'time_s'),
                ('trial_result', None, None, 'time_s')]
    for topic, field, rows_key, clock in channels:
        if field:
            data = json.loads((folder / run[field]).read_text())
            if data['run_id'] != run['run_id']:
                raise ValueError(f"Mismatched {field} for {run['run_id']}")
            rows = data[rows_key]
        else:
            rows = [run]
        schema = writer.register_schema(topic, 'jsonschema', b'{"type":"object"}')
        channel = writer.register_channel('/course/'+topic, 'json', schema)
        for row in rows:
            stamp = round(row[clock]*1e9)
            writer.add_message(channel, stamp, json.dumps(row, sort_keys=True, allow_nan=False).encode(), stamp)
    writer.finish()
    buf.seek(0)
    messages = list(make_reader(buf, validate_crcs=True).iter_messages(topics=['/course/trial_result']))
    if len(messages) != 1 or json.loads(messages[0][2].data) != run:
        raise ValueError("MCAP result verification failed")
    return buf.getvalue()


def sync(index, store):
    seen = set()
    for ref in json.loads(index.read_text())['manifests']:
        manifest = index.parent / ref
        for run in json.loads(manifest.read_text())['runs']:
            if run.get('cohort') != 'matched_friction':
                continue
            uid = run['run_id']
            if not uid.isalnum() or uid in seen:
                raise ValueError(f"Invalid or duplicate run ID: {uid}")
            seen.add(uid)
            remote = f'pathproof/measured/{uid}'
            names = ('metadata.json', 'trial.mcap')
            present = set()
            if store:
                prefix = f'uploads/sdk-uploads/{remote}/'
                present = {item.key.removeprefix(prefix) for item in store.list_files(path=remote,recursive=True)
                           if item.key.startswith(prefix)}
            if all(name in present for name in names):
                continue
            recording = encode(manifest.parent, run)
            if store:
                with tempfile.TemporaryDirectory() as tmp:
                    folder = Path(tmp)
                    (folder/names[0]).write_text(json.dumps(run, indent=2))
                    (folder/names[1]).write_bytes(recording)
                    for name in names:
                        if name not in present:
                            store.upload_file(str(folder/name), path=remote, overwrite=False)
            print(f"{uid}: {len(recording)} bytes", flush=True)
    return len(seen)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('index', type=Path)
    parser.add_argument('--upload', action='store_true')
    args = parser.parse_args()
    if args.upload:
        from alloy import storage
        with storage.connect() as client:
            count = sync(args.index, client)
    else:
        count = sync(args.index, None)
    print(f'{count} indexed measured trials checked')
