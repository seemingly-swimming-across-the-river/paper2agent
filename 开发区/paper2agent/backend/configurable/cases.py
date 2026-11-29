"""Host-side synthetic acceptance cases, never provider-facing private truth."""
CASES={
 'prefix_energy':{'task':{'title':'Prefix energy','material':'For a numeric list, return cumulative sums of squares in input order. Example shape: one output per input. Python standard library only.','inputs':[2,-3,0,4],'output_contract':'list of finite numbers, same length as input'},'truth':[4,13,13,29]},
 'group_means':{'task':{'title':'Grouped means','material':'Given records with group and value, return a dictionary mapping each group to the arithmetic mean of its values. Python standard library only.','inputs':[{'group':'red','value':2},{'group':'blue','value':8},{'group':'red','value':6}],'output_contract':'dictionary from group strings to finite numeric means'},'truth':{'red':4,'blue':8}}
}
SOURCES={
 'Prefix energy': 'def solve(data):\n    result=[]\n    total=0\n    for value in data:\n        total += value * value\n        result.append(total)\n    return result\n',
 'Grouped means': 'def solve(data):\n    groups={}\n    for row in data:\n        groups.setdefault(row["group"], []).append(row["value"])\n    return {key: sum(values)/len(values) for key,values in groups.items()}\n'
}

def substitute(stage,payload):
    public=payload['public']
    if stage=='intake':
        return {'objective':public['task']['title'],'output_contract':public['task']['output_contract'],'evidence':'user experiment material','unresolved':[]}
    if stage=='coding':return {'source':SOURCES[public['task']['title']]}
    return {'summary':'本地替代响应；以宿主机器评价为准。'}
