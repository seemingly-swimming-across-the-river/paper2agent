"""Read-only archive inventory; never execute or extract archived code."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile


def scan(archive, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    counts, selected, rejected = {}, [], []
    with tarfile.open(archive, 'r|gz') as stream, (output / 'members.jsonl').open('w') as index:
        for member in stream:
            path = PurePosixPath(member.name)
            safe = not path.is_absolute() and '..' not in path.parts
            row = {'path': member.name, 'bytes': member.size, 'regular': member.isfile(), 'safe': safe}
            index.write(json.dumps(row) + '\n')
            if not safe or member.issym() or member.islnk():
                rejected.append(member.name)
                continue
            if len(path.parts) < 2:
                continue
            task = path.parts[1]
            counts[task] = counts.get(task, 0) + 1
            # Small source/configuration metadata only; data and evaluation truth stay archived.
            if task in ('timevae', 'bspm', 'itransformer') and member.isfile() and member.size <= 160_000 and path.suffix in ('.py', '.yaml', '.yml', '.json', '.md', '.txt', '.sh') and len(path.parts) <= 4:
                data = stream.extractfile(member).read()
                selected.append({'path': member.name, 'sha256': hashlib.sha256(data).hexdigest(), 'text': data.decode('utf-8', errors='replace')})
                (output / 'metadata.json').write_text(json.dumps(selected, ensure_ascii=False, indent=2))
    (output / 'metadata.json').write_text(json.dumps(selected, ensure_ascii=False, indent=2))
    result = {'archive': str(Path(archive).resolve()), 'archive_bytes': Path(archive).stat().st_size, 'counts': counts, 'rejected_links_or_paths': rejected, 'selected_metadata_files': len(selected), 'complete': True}
    (output / 'inventory.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('archive')
    parser.add_argument('output')
    args = parser.parse_args()
    scan(args.archive, args.output)
