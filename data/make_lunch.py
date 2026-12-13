"""교내 식당 대기 모의실험. 표준 라이브러리만 사용한다."""
from pathlib import Path
from random import Random
import csv

def generate():
    rng=Random(2089027)
    train, future=[],[]
    for i in range(1,2031):
        # 도착 당시 앞에 선 인원, 가동 창구 수, 직전 고객들의 평균 처리 초
        n=rng.randint(1,65)
        desks=rng.randint(2,5)
        seconds=rng.randint(25,80)
        # 처리 지연 및 개인차는 입력에서 관측할 수 없는 오차다.
        wait=(n+1)*seconds/desks+rng.gauss(0,80)
        if i>2000:
            future.append([i,n,desks,seconds])
            continue
        x=[n,desks,seconds]
        if i<=1600 and i%10==0:
            k=i//10
            x[k%3]=['','unknown',999999][(k//3)%3]
        train.append([i,*x,'LONG' if wait>=600 else 'SHORT','TRAIN' if i<=1600 else 'TEST','Y'])
    fields=['case_id','queue_size','open_desks','service_sec']
    for name,header,rows in [('lunch',fields+['label','split','use_yn'],train),('lunch_prediction',fields,future)]:
        with Path(__file__).with_name(name+'.csv').open('w',encoding='utf-8',newline='') as out:
            writer=csv.writer(out)
            writer.writerow(header)
            writer.writerows(rows)

if __name__=='__main__':
    generate()
