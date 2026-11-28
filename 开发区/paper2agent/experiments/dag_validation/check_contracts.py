"""Validate D08 examples against a pinned D01 schema export, without running D01."""
import argparse
import hashlib
import json
from pathlib import Path
from jsonschema import Draft202012Validator


def check(schema_path, examples):
    schemas=json.loads(Path(schema_path).read_text())
    examples=Path(examples)
    positive=[]
    item=json.loads((examples/'integration_input.json').read_text())
    Draft202012Validator(schemas['TaskInput']).validate(item)
    positive.append('TaskInput')
    events=[]
    for name in ('events_success.json','events_failure.json'):
        for event in json.loads((examples/name).read_text()):
            Draft202012Validator(schemas['StageEvent']).validate(event)
            for artifact in event['artifact_refs']:
                Draft202012Validator(schemas['ArtifactRef']).validate(artifact)
            events.append(event)
    negative=[]
    for label,event in [('task_status_is_not_stage_status',dict(events[0],status='needs_input')),
                        ('extra_field_rejected',dict(events[0],provenance='real_training_data_diagnostic'))]:
        if not list(Draft202012Validator(schemas['StageEvent']).iter_errors(event)):
            raise ValueError('expected contract rejection: '+label)
        negative.append(label)
    provenance=schemas['RunManifest']['properties']['provenance']
    if 'const' not in provenance or provenance['const']!='demo':
        raise ValueError('D01 provenance changed; revise mapping audit')
    return {'schema_sha256':hashlib.sha256(Path(schema_path).read_bytes()).hexdigest(),
            'valid_inputs':len(positive),'valid_events':len(events),'artifact_refs_validated':True,
            'negative_checks':negative,'run_manifest_provenance':provenance,
            'live_api_tested':False,'temporal_tested':False,
            'remaining_mapping_blocker':'real diagnostic must not be relabeled demo; shared contract revision needed'}

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--schema',required=True)
    parser.add_argument('--examples',default=str(Path(__file__).resolve().parent))
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    result=check(args.schema,args.examples)
    Path(args.output).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
