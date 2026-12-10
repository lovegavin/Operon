import re, os
ROOT='.audit-tree'
F={}
for dirpath,_,fs in os.walk(ROOT):
    for f in fs:
        F[os.path.relpath(os.path.join(dirpath,f),ROOT).replace('\\','/')]=1
PREF=('operon/','src/','installer/','desktop/','tests/','scripts/','docs/','.github/','frontend/','library/')
for name,p in [('desktop','.audit-head/desktop.md'),('sandbox','.audit-head/sandbox.md')]:
    L=open(p,encoding='utf-8').read().split('\n')
    pat=re.compile(r'(?P<path>(?:operon|src|installer|desktop|tests|scripts|docs|frontend|library)/[\w./-]+\.(?:py|cs|md|json|yml|yaml|toml|ps1|sh|proto|txt))(?::(?P<rng>\d+(?:-\d+)?(?:,\s*\d+(?:-\d+)?)*))?')
    probs=[]; n=0
    for i,l in enumerate(L,1):
        for m in pat.finditer(l):
            path=m.group('path'); rng=m.group('rng'); n+=1
            if path not in F:
                probs.append((i,path,'NOFILE')); continue
            if rng:
                cnt=sum(1 for _ in open(os.path.join(ROOT,path),'rb'))
                for part in re.split(r',\s*',rng):
                    a=int(part.split('-')[0]); b=int(part.split('-')[-1])
                    if a<1 or b>cnt or a>b: probs.append((i,f'{path}:{rng}',f'OUT({cnt})'))
    print(f'== {name}: {n} citations, {len(probs)} problems')
    for x in probs: print('  L%d %s %s'%x)
    # bare tests refs without dir
    for i,l in enumerate(L,1):
        if re.search(r'`tests/[\w./-]+\.py',l) and not re.search(r'tests/[\w./-]+\.py:',l):
            pass
