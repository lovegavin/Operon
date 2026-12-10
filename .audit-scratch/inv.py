import re
for name,p,pre in [('desktop','.audit-head/desktop.md','TC-DSK'),('sandbox','.audit-head/sandbox.md','SBX')]:
    L=open(p,encoding='utf-8').read().split('\n')
    cap={}; declared={}
    for i,l in enumerate(L,1):
        c=[x.strip() for x in l.strip().strip('|').split('|')]
        if len(c)==9 and re.match(r'^\|?%s-\d{3}'%pre,l):
            cap.setdefault(c[1],[]).append(c[0])
        m=re.match(r'^\| (C-[A-Z]+-\d+) \|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|',l)
        if m: declared[m.group(1)]=(m.group(5).strip(),m.group(6).strip(),i)
    print('==',name,'caps in rows',len(cap),'declared',len(declared))
    for k in sorted(set(cap)|set(declared)):
        act=sorted(cap.get(k,[])); decl=declared.get(k)
        rng=decl[0] if decl else 'ABSENT'
        print(f'  {k}: rows={len(act)} {(" ".join(act))[:70]} | declared={rng[:40]}')
