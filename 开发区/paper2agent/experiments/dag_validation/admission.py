"""Fail-closed formal-run admission; does not start training or claim reproduction."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlparse

REQUIRED=('paper_target','data_identity','split_protocol','training_protocol','evaluator_protocol',
          'scaffold_scope','framework_runtime','production_isolation','resource_budget','paired_freeze')


def artifact(path):
    path=Path(path).resolve();data=path.read_bytes()
    return {'artifact_id':hashlib.sha256(data).hexdigest(), 'uri':path.as_uri(),
            'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data),'media_type':'application/pdf' if path.suffix=='.pdf' else 'application/json'}


def verify(reference):
    uri=urlparse(reference['uri'])
    if uri.scheme!='file' or uri.netloc:raise ValueError('local admission verifier requires local file reference')
    path=Path(unquote(uri.path));data=path.read_bytes()
    if len(data)!=reference['size_bytes'] or hashlib.sha256(data).hexdigest()!=reference['sha256']:
        raise ValueError('evidence integrity mismatch: '+str(path))


def assess(spec):
    missing=set(REQUIRED)-set(spec['checks'])
    if missing:raise ValueError('missing mandatory checks: '+','.join(sorted(missing)))
    blockers=[]
    for key in REQUIRED:
        check=spec['checks'][key]
        if check['status'] not in ('passed','needs_input','pending','blocked'):raise ValueError('invalid check status')
        if check['status']=='passed' and not check.get('evidence_refs'):raise ValueError('passed check requires evidence')
        for reference in check.get('evidence_refs',[]):verify(reference)
        if check['status']!='passed':
            blockers.append({'check':key,'status':check['status'],'reason':check['reason'],'release_condition':check['release_condition']})
    if spec.get('unresolved'):
        blockers.append({'check':'unresolved_protocol','status':'needs_input','reason':spec['unresolved'],'release_condition':'resolve and version the protocol before freezing'})
    if not spec.get('frozen'):
        blockers.append({'check':'spec_not_frozen','status':'needs_input','reason':'draft specification','release_condition':'freeze a new revision only after resolving all checks'})
    return {'schema_version':'1.0.0','task_id':spec['task_id'],'revision':spec['revision'],
            'evidence_kind':'admission_audit','status':'needs_input' if blockers else 'admitted',
            'formal_runs_started':0,'metrics':[],'blockers':blockers,
            'note':'admission is a prerequisite, never evidence of completed execution; check assertions remain host-reviewed'}


def export(spec_path,output):
    spec_path=Path(spec_path);spec=json.loads(spec_path.read_text());result=assess(spec)
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    (output/'admission-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    result_ref=artifact(output/'admission-result.json')
    blocked=result['status']!='admitted'
    stages=[{'stage':'intake','status':'failed' if blocked else 'succeeded','summary':'准入未通过，等待协议与运行条件' if blocked else '准入通过；尚未运行', 'artifact_refs':[artifact(spec_path),result_ref]},
            {'stage':'coding','status':'skipped' if blocked else 'pending','summary':'未启动正式训练','artifact_refs':[]},
            {'stage':'evaluation','status':'succeeded' if blocked else 'pending','summary':'仅生成准入阻塞摘要，无正式指标' if blocked else '尚未评分','artifact_refs':[result_ref]}]
    task_status='needs_input' if blocked else 'queued'
    view={'schema_version':'1.0.0','task_id':spec['task_id'],'revision':spec['revision'],
          'title':'iTransformer Traffic 96→96 正式任务准入','status':task_status,'stages':stages,
          'field_errors':{b['check']:str(b['reason']) for b in result['blockers']},'artifact_refs':[result_ref]}
    events=[{'schema_version':'1.0.0','task_id':spec['task_id'],'revision':spec['revision'],'event_id':i+1,
             'stage':s['stage'],'status':s['status'],'timestamp':datetime.now(timezone.utc).isoformat(),
             'attempt_id':'admission-r'+str(spec['revision']),'message':s['summary'],
             'error_code':'ADMISSION_BLOCKED' if blocked and s['stage']=='intake' else None,'artifact_refs':s['artifact_refs']} for i,s in enumerate(stages)]
    task_input={'schema_version':'1.0.0','title':view['title'],'paper_ref':spec['paper']['ref'],
                'experiment_request':'准备 Traffic lookback=96 horizon=96 的论文复现；先解决准入报告的未决项，不启动正式训练。',
                'code_refs':[],'datasets':[],'evaluation_request':'正式评估协议未冻结；此样例仅用于准入摘要对接，不构成真实执行请求。',
                'budget_profile':{'max_seconds':30,'max_attempts':1},'demo_scenario':'success'}
    for name,value in [('task-input.json',task_input),('task-view.json',view),('stage-events.json',events)]:
        (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--spec',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    result=export(args.spec,args.output);print(json.dumps({'status':result['status'],'blocker_count':len(result['blockers']),'formal_runs_started':0}))
    raise SystemExit(0 if result['status']=='admitted' else 2)
