import io,tarfile
from backend.benchmark_suite.catalog import catalog,source_facts

def test_inventory_does_not_execute_and_refuses_path_escape(tmp_path):
    archive=tmp_path/'tiny.tar.gz'
    with tarfile.open(archive,'w:gz') as stream:
        for name,raw in [('reproducebench/dkd/dataloader.py',b''),('reproducebench/dkd/run_dkd.py',b'import torch\nraise RuntimeError("must not execute")\n'),('../escape.py',b'x')]:
            member=tarfile.TarInfo(name);member.size=len(raw);stream.addfile(member,io.BytesIO(raw))
    result=catalog(archive,tmp_path/'out')
    assert len(result['tasks'])==14 and result['execution_runs']==0
    dkd=next(t for t in result['tasks'] if t['task_id']=='dkd')
    assert dkd['source_facts']['run_dkd.py']['imports']==['torch']
    assert 'no_nonempty_dataloader' in dkd['blockers']
    assert all(t['status']=='not_admitted' and not t['full_execution_verified'] for t in result['tasks'])
    assert result['rejected_paths']==['../escape.py'] and not (tmp_path/'escape.py').exists()

def test_invalid_source_never_inferred_runnable():
    assert not source_facts(b'def bad(')['syntax_valid']
    assert source_facts(b'')['empty']
