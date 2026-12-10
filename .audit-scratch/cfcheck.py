import re
spec=open('.audit-head/sandbox.md',encoding='utf-8').read().split('\n')
rows={}
for i,l in enumerate(spec,1):
    m=re.match(r'^\|?\s*(SBX-\d{3})\s*\|',l)
    if not m: continue
    cells=[c.strip() for c in l.strip().strip('|').split('|')]
    if len(cells)!=9: continue
    cf=set(re.findall(r'CF-(\d+)',cells[7]))
    rows[m.group(1)]=(int(cf and max(cf) if False else 0), cf, cells[1], i)
cfrows={k:(sorted(v[1],key=int),v[1]) for k,v in rows.items()}
# guard map
guard={}
for i,l in enumerate(spec,1):
    m=re.match(r'^\| (CF-(\d+)) \|([^|]*)\|([^|]*)\|([^|]*)\|',l)
    if not m: continue
    cs=re.findall(r'SBX-(\d{3})',m.group(4))
    guard['CF-'+m.group(2)]=(set('SBX-'+c for c in cs), m.group(5).strip(), i)
print('guard entries',len(guard),'rows',len(rows))
print('\n-- guard cases whose row does NOT cite that CF --')
for cf,(cs,st,ln) in guard.items():
    for c in sorted(cs):
        r=rows.get(c)
        if not r: print(cf,'missing row',c,'@',ln); continue
        if cf[3:] not in r[1]:
            print(f'{cf} -> {c} (row cap {r[2]}, row CFs {sorted(r[1],key=int)}, guardline {ln}, rowline {r[3]})')
print('\n-- rows citing a CF not mapped to them in guard --')
for c,(n,cf,cap,ln) in sorted(rows.items()):
    for f in cf:
        k='CF-'+f
        if k in guard and c not in guard[k][0]:
            print(f'{c} cites {k} but guard {k} = {sorted(guard[k][0])}')
print('\n-- CF ids referenced in spec --')
print(sorted({int(x) for l in spec for x in re.findall(r'CF-(\d+)',l)}))
print('\n-- rows with empty/odd traceability --')
for c,(n,cf,cap,ln) in sorted(rows.items()):
    if not cf and 'CF-' not in spec[ln-1]: print(c,cap,spec[ln-1][:120])
