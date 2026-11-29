"""Select only the named training NPZ; never extract archive paths or execute code."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

MEMBER = 'reproducebench/timevae/source/sine_subsampled_train_perc_20.npz'
MAX_BYTES = 4 * 1024 * 1024


def prepare(archive, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    data = None
    with tarfile.open(archive, 'r|gz') as stream:
        for member in stream:
            if member.name == MEMBER:
                if not member.isfile() or member.size > MAX_BYTES:
                    raise ValueError('invalid or oversized training input')
                data = stream.extractfile(member).read(MAX_BYTES + 1)
                if len(data) != member.size:
                    raise ValueError('training input size mismatch')
                break
    if data is None:
        raise ValueError('training member missing')
    path = destination / 'training_source.npz'
    path.write_bytes(data)
    path.chmod(0o444)
    record = {'archive': str(Path(archive).resolve()), 'member': MEMBER,
              'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
              'use': 'engineering diagnostic only; not official evaluation',
              'source_version': 'content sha256; upstream dataset version unknown'}
    (destination / 'source.json').write_text(json.dumps(record, indent=2)+'\n')
    print(json.dumps(record))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('archive')
    parser.add_argument('destination')
    args = parser.parse_args()
    prepare(args.archive, args.destination)
