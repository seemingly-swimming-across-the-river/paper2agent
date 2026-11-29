"""Inventory archive material without executing reference implementations."""
import argparse,ast,hashlib,json,tarfile
from pathlib import Path,PurePosixPath

TASKS=('humanmac','WBDM','dkd','dat','nbfnet','tdgnn','simvp','itransformer','iebins','lsm','timevae','bspm','sfnet','swinunet')

def source_facts(raw):
    if not raw:return {'empty':True,'syntax_valid':False,'imports':[]}
    try:tree=ast.parse(raw.decode('utf-8'))
    except (SyntaxError,UnicodeDecodeError):return {'empty':False,'syntax_valid':False,'imports':[]}
    imports=set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.update(x.name.split('.')[0] for x in node.names)
        elif isinstance(node,ast.ImportFrom) and node.module:imports.add(node.module.split('.')[0])
    return {'empty':False,'syntax_valid':True,'imports':sorted(imports)}

def catalog(archive,output):
    archive=Path(archive);output=Path(output);output.mkdir(parents=True,exist_ok=False)
    tasks={name:{'task_id':name,'member_count':0,'regular_bytes':0,'top_level_files':[],'source_facts':{},'paper_identity_verified':False,'protocol_frozen':False,'full_execution_verified':False,'independent_scoring_verified':False,'status':'not_admitted','blockers':['paper_target_and_protocol_not_frozen','method_adapter_not_validated','environment_and_resource_budget_not_admitted','independent_evaluator_not_validated']} for name in TASKS}
    rejected=[]
    with tarfile.open(archive,'r|gz') as stream:
        for member in stream:
            p=PurePosixPath(member.name)
            if p.is_absolute() or '..' in p.parts or member.issym() or member.islnk():rejected.append(member.name);continue
            if len(p.parts)<2 or p.parts[0]!='reproducebench' or p.parts[1] not in tasks:continue
            task=tasks[p.parts[1]];task['member_count']+=1
            if not member.isfile():continue
            task['regular_bytes']+=member.size
            if len(p.parts)!=3:continue
            entry={'path':member.name,'size_bytes':member.size};task['top_level_files'].append(entry)
            if member.size<=200000 and p.suffix in ('.py','.json','.yaml','.yml','.md','.txt','.sh'):
                raw=stream.extractfile(member).read();entry['sha256']=hashlib.sha256(raw).hexdigest()
                folder=output/'host-reference'/p.parts[1];folder.mkdir(parents=True,exist_ok=True);(folder/p.name).write_bytes(raw)
                if p.suffix=='.py':task['source_facts'][p.name]=source_facts(raw)
    for task in tasks.values():
        loaders=[v for k,v in task['source_facts'].items() if k.startswith('dataloader')]
        if not loaders or all(v['empty'] for v in loaders):task['blockers'].insert(0,'no_nonempty_dataloader')
        if not task['top_level_files']:task['blockers'].insert(0,'task_material_missing')
    result={'version':'1.0.0','source':{'archive':str(archive.resolve()),'size_bytes':archive.stat().st_size},'tasks':list(tasks.values()),'task_count':len(tasks),'distinct_paper_count':None,'complete_archive_scan':True,'rejected_paths':rejected,'execution_runs':0,'note':'Reference snapshots are host-only. Imports and member counts do not establish method correctness or runnability.'}
    (output/'catalog.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--archive',required=True);p.add_argument('--output',required=True);a=p.parse_args();r=catalog(a.archive,a.output);print(json.dumps({'tasks':r['task_count'],'complete':r['complete_archive_scan'],'execution_runs':0}))
