SET DEFINE OFF
WHENEVER SQLERROR EXIT SQL.SQLCODE ROLLBACK
ALTER SESSION SET NLS_NUMERIC_CHARACTERS='.,';
CREATE OR REPLACE PROCEDURE OML_CREATIVE_RUN(
 p_action IN VARCHAR2, p_mode IN VARCHAR2,
 p_result OUT SYS_REFCURSOR, p_sql OUT CLOB
) AUTHID CURRENT_USER AS
 v_model VARCHAR2(30);
 v_count NUMBER;
 v_labels NUMBER;
 opts DBMS_DATA_MINING.SETTING_LIST;
 attrs CONSTANT VARCHAR2(200) := ' USING queue_size, open_desks, service_sec)';
 -- 예측에도 동일한 숫자 변환 및 물리 범위를 적용한다.
 PROCEDURE prepare_rows(kind_in VARCHAR2) IS
 BEGIN
   DELETE FROM OML_CREATIVE_PREPARED WHERE prep_mode=p_mode
     AND ((kind_in='DATA' AND source_kind IN ('TRAIN','TEST'))
       OR (kind_in='PREDICT' AND source_kind='PREDICT'));
   INSERT INTO OML_CREATIVE_PREPARED
     (prep_mode,source_kind,case_id,queue_size,open_desks,service_sec,label,use_yn,fit_yn,exclude_reason)
   WITH inputs AS (
     SELECT case_id,queue_size,open_desks,service_sec,label,split AS src,use_yn
       FROM OML_CREATIVE_DATA WHERE kind_in='DATA'
     UNION ALL
     SELECT case_id,queue_size,open_desks,service_sec,NULL,'PREDICT','Y'
       FROM OML_CREATIVE_PREDICT WHERE kind_in='PREDICT'
   ), nums AS (
     SELECT case_id,src,label,use_yn,
       TO_NUMBER(queue_size DEFAULT NULL ON CONVERSION ERROR) AS q,
       TO_NUMBER(open_desks DEFAULT NULL ON CONVERSION ERROR) AS desks,
       TO_NUMBER(service_sec DEFAULT NULL ON CONVERSION ERROR) AS sec
     FROM inputs
   ), checked AS (
     SELECT nums.*,
       CASE WHEN p_mode='RAW' OR (q BETWEEN 0 AND 120 AND q=TRUNC(q)) THEN q END AS nq,
       CASE WHEN p_mode='RAW' OR (desks BETWEEN 1 AND 8 AND desks=TRUNC(desks)) THEN desks END AS nd,
       CASE WHEN p_mode='RAW' OR sec BETWEEN 5 AND 180 THEN sec END AS ns
     FROM nums
   ), reasons AS (
     SELECT checked.*,
       CASE WHEN src='PREDICT' THEN '예측 전용'
            WHEN src='TEST' THEN '고정 TEST'
            WHEN use_yn='N' THEN '사용 제외'
            WHEN p_mode='CLEAN' AND nq IS NULL THEN '대기 인원 오류'
            WHEN p_mode='CLEAN' AND nd IS NULL THEN '창구 수 오류'
            WHEN p_mode='CLEAN' AND ns IS NULL THEN '처리 시간 오류' END AS why
     FROM checked
   )
   SELECT p_mode,src,case_id,nq,nd,ns,label,use_yn,
          CASE WHEN src='TRAIN' AND why IS NULL THEN 'Y' ELSE 'N' END,why
   FROM reasons;
 END;
BEGIN
 IF USER<>SYS_CONTEXT('USERENV','CURRENT_SCHEMA') OR p_mode IS NULL OR p_mode NOT IN ('RAW','CLEAN') THEN
   RAISE_APPLICATION_ERROR(-20001,'계정 및 RAW/CLEAN 확인');
 END IF;
 v_model := 'OML_CREATIVE_'||p_mode||'_MODEL';
 SELECT (SELECT COUNT(*) FROM OML_CREATIVE_DATA)+(SELECT COUNT(*) FROM OML_CREATIVE_PREDICT)
 INTO v_count FROM dual;
 IF v_count>10000 THEN RAISE_APPLICATION_ERROR(-20002,'원본 합계 10000건 초과'); END IF;
 SELECT COUNT(*) INTO v_count FROM OML_CREATIVE_DATA a JOIN OML_CREATIVE_PREDICT b ON a.case_id=b.case_id;
 IF v_count>0 THEN RAISE_APPLICATION_ERROR(-20003,'예측 식별키 중복'); END IF;
 IF p_action IN ('VALIDATE','PREPARE','TRAIN','INIT','RETRAIN','ADD_TRAIN') THEN
   SELECT COUNT(*),COUNT(DISTINCT label) INTO v_count,v_labels
   FROM OML_CREATIVE_DATA WHERE split='TRAIN' AND use_yn='Y';
   IF v_count<4 OR v_labels<>2 THEN RAISE_APPLICATION_ERROR(-20004,'TRAIN 정답 확인'); END IF;
 END IF;
 IF p_action='VALIDATE' THEN
   p_sql:='SELECT ''VALIDATED'' AS status FROM dual';
   OPEN p_result FOR p_sql;
   RETURN;
 ELSIF p_action='PREPARE' THEN
   SAVEPOINT before_prepare;
   BEGIN
     prepare_rows('DATA');
     p_sql:='SELECT * FROM OML_CREATIVE_PREPARED WHERE prep_mode=:m AND source_kind IN (''TRAIN'',''TEST'') ORDER BY case_id';
     OPEN p_result FOR p_sql USING p_mode;
   EXCEPTION WHEN OTHERS THEN ROLLBACK TO before_prepare; RAISE;
   END;
   COMMIT;
   RETURN;
 END IF;
 SELECT COUNT(*) INTO v_count FROM user_mining_models WHERE model_name=v_model;
 IF p_action='INIT' AND v_count>0 THEN RAISE_APPLICATION_ERROR(-20020,'기존 모델 있음'); END IF;
 IF p_action IN ('RETRAIN','DELETE','ADD_TRAIN','PREDICT','EVALUATE') AND v_count=0 THEN
   RAISE_APPLICATION_ERROR(-20021,'최초 학습 필요');
 END IF;
 IF p_action='DELETE' THEN
   p_sql:='BEGIN DBMS_DATA_MINING.DROP_MODEL('''||v_model||'''); END;';
   DBMS_DATA_MINING.DROP_MODEL(v_model);
   OPEN p_result FOR SELECT v_model model_name,p_mode variant,'DELETED' status FROM dual;
 ELSIF p_action IN ('INIT','TRAIN','RETRAIN','ADD_TRAIN') THEN
   SELECT COUNT(DISTINCT label) INTO v_labels FROM OML_CREATIVE_PREPARED
    WHERE prep_mode=p_mode AND source_kind='TRAIN' AND fit_yn='Y' AND use_yn='Y';
   IF v_labels<>2 THEN RAISE_APPLICATION_ERROR(-20022,'학습용 두 등급 필요'); END IF;
   p_sql:='SELECT case_id,queue_size,open_desks,service_sec,label FROM OML_CREATIVE_PREPARED
           WHERE prep_mode='''||p_mode||''' AND source_kind=''TRAIN'' AND fit_yn=''Y'' AND use_yn=''Y''';
   opts('ALGO_NAME'):='ALGO_DECISION_TREE';
   opts('PREP_AUTO'):='ON';
   opts('TREE_TERM_MAX_DEPTH'):='6';
   IF v_count>0 THEN DBMS_DATA_MINING.DROP_MODEL(v_model); END IF;
   DBMS_DATA_MINING.CREATE_MODEL2(model_name=>v_model,mining_function=>'CLASSIFICATION',
     data_query=>p_sql,set_list=>opts,case_id_column_name=>'CASE_ID',target_column_name=>'LABEL');
   OPEN p_result FOR SELECT v_model model_name,p_mode variant,'CREATED' status FROM dual;
 ELSIF p_action='EVALUATE' THEN
   p_sql:='SELECT '''||p_mode||''' variant,actual,predicted,COUNT(*) n FROM (
     SELECT label actual,PREDICTION('||v_model||attrs||' predicted
     FROM OML_CREATIVE_PREPARED WHERE prep_mode=:m AND source_kind=''TEST'' AND use_yn=''Y'')
     GROUP BY actual,predicted';
   OPEN p_result FOR p_sql USING p_mode;
 ELSIF p_action='PREDICT' THEN
   SAVEPOINT before_predict;
   BEGIN
     prepare_rows('PREDICT');
     p_sql:='SELECT case_id,PREDICTION('||v_model||attrs||' predicted,
       PREDICTION_PROBABILITY('||v_model||attrs||' probability
       FROM OML_CREATIVE_PREPARED WHERE prep_mode=:m AND source_kind=''PREDICT'' ORDER BY case_id';
     OPEN p_result FOR p_sql USING p_mode;
   EXCEPTION WHEN OTHERS THEN ROLLBACK TO before_predict; RAISE;
   END;
   COMMIT;
 ELSE RAISE_APPLICATION_ERROR(-20005,'지원하지 않는 작업');
 END IF;
END;
/
SHOW ERRORS PROCEDURE OML_CREATIVE_RUN
