"""Single approved synthetic campaign, durable reservation before one-shot requests."""
import fcntl
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import time
from backend.d10.paid_provider import https_transport,read_key_file
from backend.paid3.provider import _atomic

MODEL='deepseek-v4-pro'
CAMPAIGN='D08-paid-full-20261129-01'
ROOT=Path('/home/heli/文档/ChatGPT/paper2agent-data/evidence')/CAMPAIGN
RESERVATION=Decimal('0.5')

class PaidTransport:
    def __init__(self,key_file,*,transport=https_transport,root=ROOT):
        self.root=Path(root);self.key_file=Path(key_file);self.transport=transport
        self.authorized=False;self.completed_calls=0
        auth=json.loads((self.root/'authorization.json').read_text())
        if auth.get('campaign')!=CAMPAIGN or auth.get('limit_yuan')!='20' or auth.get('model')!=MODEL or auth.get('scope')!='synthetic_only':raise ValueError('authorization mismatch')
        self.authorized=True
    def __call__(self,stage,payload):
        public=payload['public']
        if stage not in ('intake','coding','evaluation'):raise ValueError('invalid stage')
        # Model sees synthetic task fields only; IDs, host paths and private truth stay local.
        allowed={'task','instruction'} if stage=='intake' else {'task','spec','instruction'} if stage=='coding' else {'metrics','instruction','evaluation_sha256'}
        if set(public)!=allowed:raise ValueError('public fields outside reviewed scope')
        data=json.loads(json.dumps(public))
        if 'spec' in data:
            data['spec']={k:v for k,v in data['spec'].items() if k in ('objective','output_contract','evidence','unresolved')}
        serialized=json.dumps(data,ensure_ascii=False)
        if len(serialized.encode())>12000 or '/home/' in serialized or 'truth_sha256' in serialized:raise ValueError('public material rejected')
        schemas={'intake':'{"objective":"text","output_contract":"copy exactly from task","evidence":"text","unresolved":[]}', 'coding':'{"source":"def solve(data): ..."}', 'evaluation':'{"summary":"explanation of given metrics in Chinese"}'}
        messages=[{'role':'system','content':'MANDATORY OUTPUT SHAPE FOR THIS STAGE: '+schemas[stage]+'. Return ONLY those keys. Never echo the user payload. '+'Return exactly one JSON object, no markdown. Synthetic numerical experiment. Follow the requested field schema. Copy the output_contract string exactly in intake. Do not include task IDs or file paths.'},{'role':'user','content':serialized}]
        request={'model':MODEL,'messages':messages,'temperature':0,'stream':False,'max_tokens':2048,'thinking':{'type':'disabled'},'response_format':{'type':'json_object'}}
        raw=json.dumps(request,ensure_ascii=False).encode()
        if len(raw)>16384:raise ValueError('input exceeds conservative token reservation')
        with (self.root/'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            ledger_path=self.root/'ledger.json'
            ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {'campaign':CAMPAIGN,'limit_yuan':'20','actual_cost_yuan':None,'attempts':[]}
            rows=ledger['attempts']
            if any(r['status']!='completed' for r in rows):raise RuntimeError('unknown prior result; manual reconciliation required')
            if len(rows)>=10 or RESERVATION*(len(rows)+1)>Decimal('20'):raise RuntimeError('campaign reservation exhausted')
            if any(r['run_id']==payload['run_id'] and r['stage']==stage and r['revision']==payload['revision'] for r in rows):raise RuntimeError('request already attempted')
            row={'task_id':payload['task_id'],'run_id':payload['run_id'],'revision':payload['revision'],'stage':stage,'status':'in_flight_unknown','model':MODEL,'reserved_yuan':str(RESERVATION),'started_at_unix':time.time(),'payload_sha256':hashlib.sha256(raw).hexdigest(),'actual_cost_yuan':None}
            rows.append(row);_atomic(ledger_path,ledger);_atomic(self.root/f'request-{len(rows)}.json',request)
            try:
                result=self.transport(request,read_key_file(self.key_file),30)
                _atomic(self.root/f'response-{len(rows)}.json',result)
                usage=result['usage'];ni,no=usage['prompt_tokens'],usage['completion_tokens']
                if result.get('model')!=MODEL or type(ni)!=int or type(no)!=int or not 0<=ni<=16384 or not 0<=no<=2048:raise ValueError('usage or model mismatch')
                row.update(provider_reported_model=result['model'],input_tokens=ni,output_tokens=no,http_status=result.get('_p2a_http',{}).get('status'),estimated_cost_yuan=str((Decimal(ni)*9+Decimal(no)*27)/1000000))
                answer=json.loads(result['choices'][0]['message']['content'])
                if not isinstance(answer,dict):raise ValueError('not JSON object')
                row.update(status='completed',finished_at_unix=time.time());_atomic(ledger_path,ledger);self.completed_calls=len(rows);return answer
            except BaseException as exc:
                row.update(status='outcome_or_cost_unknown',error_type=type(exc).__name__,finished_at_unix=time.time());_atomic(ledger_path,ledger);raise RuntimeError('paid request uncertain; do not retry') from None
