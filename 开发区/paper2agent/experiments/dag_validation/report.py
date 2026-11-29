"""Recompute fixture scores and verify every inventoried run artifact."""
import argparse
import json
from pathlib import Path
from runner import digest, score_fixture


def summarize(root):
    rows = []
    for path in sorted(Path(root).glob('*/result.json')):
        directory = path.parent
        manifest = json.loads((directory/'artifact_manifest.json').read_text())
        for item in manifest:
            artifact = directory/item['artifact_id']
            data = artifact.read_bytes()
            if digest(data) != item['sha256'] or len(data) != item['size_bytes']:
                raise ValueError('artifact integrity failure: ' + str(artifact))
        result = json.loads(path.read_text())
        if result['metric'] is not None:
            recomputed = score_fixture(directory)
            if result['provenance'] != 'fixture' or result['metric'] != recomputed:
                raise ValueError('metric provenance or recomputation mismatch')
        rows.append(result)
    return {'runs': rows, 'actual_experiment_attempts': sum(r['actual_experiment_attempt'] for r in rows),
            'full_executions': sum(r['full_execution'] for r in rows),
            'scientific_comparison': 'not_available', 'reason': 'fixture and preflight only; no real A/B executions'}

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = summarize(args.root)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'verified_records':len(result['runs']), 'actual_experiment_attempts':result['actual_experiment_attempts']}))
