"""SQL Developer 없이 발급 계정에서 학생이 선택한 SQL 단계만 실행한다."""
import json,re
from pathlib import Path
from getpass import getpass
from backend.db import settings,connection
from backend.service import run_model
from backend.identity import roster

def statements(text):
    # 이 프로젝트의 01, 02 전용. PL/SQL 블록은 단독 슬래시로 끝난다.
    buf=[]
    for line in text.splitlines():
        s=line.strip()
        if not buf and (not s or s.startswith(('--','SET ','SHOW ','WHENEVER '))):continue
        if s=='/':
            if buf:yield '\n'.join(buf)
            buf=[]
            continue
        buf.append(line)
        if s.endswith(';') and not buf[0].startswith(('BEGIN','CREATE OR REPLACE PROCEDURE')):
            yield '\n'.join(buf).rstrip()[:-1]
            buf=[]
    if buf:raise ValueError('SQL 종료 문자를 확인하세요.')

def main():
    key={'1':'mission','2':'creative'}[input('1 공유 자전거 / 2 교내 식당 > ').strip()]
    path=Path('sql/custom')/key
    prefix='OML_'+key.upper()+'_'
    step=input('1 새 테이블과 RUN 생성 / 2 CSV 적재 후 전처리 / 3 최초 학습 > ').strip()
    if step not in ('1','2','3'):return
    user=roster()[0]['db_user']
    if user=='SET_DB_USER':raise ValueError('발급 계정부터 확인하세요.')
    cfg=settings()
    cfg.update(DB_USER=user,DB_PASSWORD=getpass(user+' DB 비밀번호 (화면에 표시되지 않음) > '))
    with connection(cfg,pooled=False) as conn:
        cur=conn.cursor()
        assert cur.execute("SELECT USER, SYS_CONTEXT('USERENV','CURRENT_SCHEMA') FROM dual").fetchone()==(user,user)
        if step=='1':
            existing=cur.execute('SELECT object_name FROM user_objects WHERE object_name IN (:1,:2,:3,:4)',[prefix+t for t in ('DATA','PREPARED','PREDICT','RUN')]).fetchall()
            if existing:raise ValueError('기존 객체 보존을 위해 중지했습니다. 웹에서 준비 상태를 확인하세요.')
            for file in ['01_tables.sql','02_procedure.sql']:
                for sql in statements((path/file).read_text('utf8')):
                    cur.execute(sql)
            errors=cur.execute("SELECT line,text FROM user_errors WHERE name=:1 AND attribute='ERROR' ORDER BY sequence",[prefix+'RUN']).fetchall()
            if errors:raise ValueError(errors[:5])
            print('등록 완료. 웹에서 새로고침 후 학습 CSV를 적재하세요.')
        else:
            action='PREPARE' if step=='2' else 'INIT'
            if step=='2':
                if cur.execute('SELECT COUNT(*) FROM '+prefix+'DATA').fetchone()[0]==0:raise ValueError('먼저 학습 CSV를 적재하세요.')
                if cur.execute('SELECT COUNT(*) FROM '+prefix+'PREPARED').fetchone()[0]:raise ValueError('준비행이 있어 중지했습니다. 다시 전처리할 때는 03_prepare.sql을 검토하세요.')
            for mode in ('RAW','CLEAN'):
                rows=run_model(conn,action,mode,procedure=prefix+'RUN',source_file=str(path/'02_procedure.sql'))
                print(mode,action,len(rows),'행')
            print('웹에서 SQL 실행 결과 연계를 누르세요.')
if __name__=='__main__':
    try:main()
    except KeyError:raise SystemExit('과제 번호를 확인하세요.')
    except Exception as exc:raise SystemExit(str(exc))
