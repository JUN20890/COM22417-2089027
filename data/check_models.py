"""표준 라이브러리로 재현하는 로컬 비교 실험. Oracle 모델·웹 진행 기록과 독립적이다."""
from collections import Counter
from statistics import median
from pathlib import Path
import csv,json
root=Path(__file__).resolve().parent
jobs=[
 ('기본','classification','prediction','signal','BUY',[(-100,1000),(0,1000),(-100,10000),(.000001,100000)],(330,360,30)),
 ('미션','examples/bike','examples/bike_prediction','label','VERY_HIGH',[(0,100)]*3,(1200,300,30)),
 ('창의','lunch','lunch_prediction','label','LONG',[(0,120),(1,8),(5,180)],(1600,400,30))]
def load(name):
    path=root/(name+'.csv')
    assert path.stat().st_size<=2097152
    with path.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert 0<len(rows)<=5000 and len({x['case_id'] for x in rows})==len(rows)
    return rows

def grow(rows,depth=0):
    counts=Counter(y for x,y in rows)
    leaf=counts.most_common(1)[0][0]
    n=len(rows)
    if n<20 or depth>=6 or len(counts)==1:return leaf
    best=sum(a*a for a in counts.values())/n
    rule=None
    for j in range(len(rows[0][0])):
        ordered=sorted(rows,key=lambda r:r[0][j])
        left,right=Counter(),counts.copy()
        for k,(x,y) in enumerate(ordered[:-1],1):
            left[y]+=1
            right[y]-=1
            if k<10 or n-k<10 or x[j]==ordered[k][0][j]:continue
            score=sum(a*a for a in left.values())/k+sum(a*a for a in right.values())/(n-k)
            if score>best+1e-9:
                best,rule=score,(j,(x[j]+ordered[k][0][j])/2)
    if rule is None:return leaf
    j,t=rule
    return j,t,*[grow([r for r in rows if (r[0][j]>t)==side],depth+1) for side in (False,True)]

def predict(node,x):
    while isinstance(node,tuple):
        j,t,a,b=node
        node=b if x[j]>t else a
    return node

def experiment(title,name,new,target,pos,bounds,expected):
    rows,future=load(name),load(new)
    train=[r for r in rows if r['split']=='TRAIN' and r['use_yn']=='Y']
    test=[r for r in rows if r['split']=='TEST' and r['use_yn']=='Y']
    assert (len(train),len(test),len(future))==expected
    assert not {r['case_id'] for r in future}&{r['case_id'] for r in rows}
    fields=list(rows[0])[1:1+len(bounds)]
    stocks=sorted({r['stock'].strip().upper() for r in train}) if title=='기본' else []
    def number(s,lo,hi):
        try:v=float(s)
        except ValueError:return None
        return v if not clean or lo<=v<=hi else None
    def features(r):
        return [number(r[f],*b) for f,b in zip(fields,bounds)]+[int(r['stock'].strip().upper()==s) for s in stocks]
    actual=[r[target] for r in test]
    out={}
    for clean in (False,True):
        data=[(features(r),r[target]) for r in train]
        if clean and not stocks:data=[r for r in data if None not in r[0]]
        med=[median(v for v in col if v is not None) for col in zip(*(x for x,y in data))]
        def fill(x):return [m if v is None else v for v,m in zip(x,med)]
        tree=grow([(fill(x),y) for x,y in data])
        guesses=[predict(tree,fill(features(r))) for r in test]
        majority=Counter(y for x,y in data).most_common(1)[0][0]
        tp=sum(a==g==pos for a,g in zip(actual,guesses))
        good=sum(a==g for a,g in zip(actual,guesses))
        def pct(n,d):return f'{100*n/d:.1f}%' if d else '—'
        out['CLEAN' if clean else 'RAW']=dict(fit=len(data),baseline=majority+' '+pct(actual.count(majority),len(test)),
            accuracy=pct(good,len(test)),errors=len(test)-good,precision=pct(tp,guesses.count(pos)),recall=pct(tp,actual.count(pos)),
            confusion=dict(Counter(a+' → '+g for a,g in zip(actual,guesses) if a!=g).most_common()),
            predictions={r['case_id']:predict(tree,fill(features(r))) for r in future})
    return out

if __name__=='__main__':
    print(json.dumps({job[0]:experiment(*job) for job in jobs},ensure_ascii=False,indent=2))
