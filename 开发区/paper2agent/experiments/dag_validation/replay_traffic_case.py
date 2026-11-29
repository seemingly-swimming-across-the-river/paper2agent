"""Validate and export the shared acceptance script. Does not call D01/D06."""
import argparse
import json
from pathlib import Path

def replay(path):
    case=json.loads(Path(path).read_text())
    assert case['private_test_results_included'] is False
    assert case['formal_runs_started']==0 and case['initial_status']=='needs_input'
    assert len({x['gap_id'] for x in case['gaps']})==len(case['gaps'])
    assert all(x['revision']==case['initial_revision'] and x['question'] and x['impact'] and x['evidence_refs'] and len(x['options'])>=2 for x in case['gaps'])
    scenarios={x['id']:x for x in case['scenarios']}
    required={'confirm_substitute','upload_verified_data','no_response','idempotent_retry','stale_revision','cross_account','worker_restart','tool_timeout','environment_missing'}
    assert set(scenarios)==required
    assert scenarios['stale_revision']['expected']['http_status']==409
    assert scenarios['confirm_substitute']['expected']['formal_training_started'] is False
    return {'version':'1.0.0','kind':'acceptance_script_validation','scenario_count':len(scenarios),'expected_traces':case['scenarios'],'api_executed':False,'temporal_executed':False,'browser_executed':False,'formal_runs_started':0}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--case',default=str(Path(__file__).with_name('traffic-case-v1.0.0.json')));p.add_argument('--output',required=True);a=p.parse_args();r=replay(a.case)
    with Path(a.output).open('x') as f:json.dump(r,f,ensure_ascii=False,indent=2)
    print(json.dumps({'scenarios':r['scenario_count'],'api_executed':False,'formal_runs_started':0}))
