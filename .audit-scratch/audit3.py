import re, os, sys, subprocess
ROOT='.audit-tree'
specs={'desktop':'.audit-head/desktop.md','sandbox':'.audit-head/sandbox.md'}
def lines(p): return open(p,encoding='utf-8').read().split('\n')
def rows(p):
    out=[]
    for i,l in enumerate(lines(p),1):
        m=re.match(r'^\|?\s*(TC-DSK-\d{3}|SBX-\d{3})\s*\|',l)
        if not m: continue
        cells=[c.strip() for c in l.strip().strip('|').split('|')]
        out.append((m.group(1),cells,i,l))
    return out
def longf(p):
    F={}
    for dirpath,_,fs in os.walk(ROOT):
        for f in fs:
            fp=os.path.join(dirpath,f); F[os.path.relpath(fp,ROOT).replace('\\','/')]=fp
    return F
F=longf(ROOT)
def linecount(rel):
    try: return sum(1 for _ in open(F[rel],'rb'))
    except: return None
report=[]
def emit(s): report.append(s); print(s)
for name,p in specs.items():
    R=rows(p)
    emit(f'\n### {name}: {len(R)} rows, {len(set(r[0] for r in R))} unique')
    bad=[(r[0],len(r[1]),r[2]) for r in R if len(r[1])!=9]
    emit(f'bad-field rows: {bad}')
    # anchors
    txt='\n'.join(lines(p))
    pat=re.compile(r'(?P<path>(?:[\w.\\/-]+/)?[\w.\\-]+\.(?:py|cs|md|json|yml|yaml|toml|ps1|sh|proto|txt))(?::(?P<rng>\d+(?:-\d+)?(?:,\s*\d+(?:-\d+)?)*))?')
    seen=set(); prob=[]
    for i,l in enumerate(lines(p),1):
        for m in pat.finditer(l):
            path=m.group('path'); rng=m.group('rng')
            if path.startswith(('http','www')): continue
            key=(path,rng,i)
            if key in seen: continue
            seen.add(key)
            rel=path.lstrip('./')
            cand=[rel] if rel in F else [k for k in F if k.endswith('/'+rel) or k==rel]
            if not cand:
                prob.append((i,path,'NOFILE')); continue
            n=linecount(cand[0])
            if rng and n:
                for part in re.split(r',\s*',rng):
                    a=int(part.split('-')[0]); b=int(part.split('-')[-1])
                    if a<1 or b>n or a>b: prob.append((i,f'{path}:{rng}',f'OUT({n})'))
    emit(f'anchor problems: {len(prob)}')
    for x in prob[:40]: emit(f'  L{x[0]} {x[1]} {x[2]}')
    # test function refs
    tf=re.compile(r'(tests/[\w./-]+\.py)::(\w+)')
    tprob=[]
    for i,l in enumerate(lines(p),1):
        for m in tf.finditer(l):
            fp=m.group(1); fn=m.group(2)
            if fp not in F: tprob.append((i,fp,fn,'NOFILE')); continue
            src=open(F[fp],encoding='utf-8',errors='replace').read()
            if not re.search(r'(def|class)\s+'+re.escape(fn)+r'\b',src): tprob.append((i,fp,fn,'NOFUNC'))
    emit(f'test-ref problems: {tprob}')
    # routes
    routes=re.findall(r'`(/api/[^`\s]+|/api/v1/[^`\s]+)`','\n'.join(lines(p)))
    regs=set()
    for fp in F:
        if fp.endswith('.py'):
            try: s=open(F[fp],encoding='utf-8',errors='replace').read()
            except: continue
            for x in re.findall(r"['\"]((?:/api|/v1)[^'\"]*)['\"]",s): regs.add(x)
    def norm(x):
        x=re.sub(r'\{[^}]*\}','*',x); x=re.sub(r'<[^>]*>','*',x); return x.rstrip('/')
    emit(f'cited routes: {sorted(set(routes))}')
    unk=[]
    for r in sorted(set(routes)):
        if not any(norm(r)==norm(x) for x in regs): unk.append(r)
    emit(f'unmatched routes: {unk}')
    # slot_state / single-instance / lease
    for kw in ['slot_state','single-instance','single instance','machine-lease','machine-level','lease']:
        hits=[i for i,l in enumerate(lines(p),1) if kw in l]
        emit(f'kw {kw!r}: {hits[:12]}')
