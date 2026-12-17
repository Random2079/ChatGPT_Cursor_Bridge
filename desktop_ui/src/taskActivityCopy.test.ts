// B-FINAL.1: the "copy event log" report must be factual, bounded and secret-free.
import {describe,expect,test} from 'vitest';
import {buildCopyReport,formatDurationRu,redactSecrets} from './taskActivityView';

const T0=1_797_000_000_000;  // fixed clock: no reliance on wall time

function snapshot(rows:any[],extra:any={}){
 return {queriedTaskId:'t1',items:rows,...extra} as any;
}

describe('buildCopyReport',()=>{
 test('includes chronology, statuses, errors and the last event',()=>{
  const report=buildCopyReport({
   taskId:'t1',alias:'BridgeCursor',title:'B-FINAL.1',execution:'Выполняется',delivery:'',
   snapshot:snapshot([
    {task_id:'t1',alias:'BridgeCursor',kind:'message',summary:'начало',at_ms:T0},
    {task_id:'t1',alias:'BridgeCursor',kind:'command',summary:'pytest',command:'pytest tests -q',
     at_ms:T0+30_000,exit_code:1,state:'failed'},
    {task_id:'t1',alias:'BridgeCursor',kind:'error',summary:'одна ошибка',at_ms:T0+60_000},
   ]),
   nowMs:T0+90_000,startedAtMs:T0,
  });
  expect(report).toContain('Ход событий задачи Bridge');
  expect(report).toContain('ID: t1');
  expect(report).toContain('Исполнитель: BridgeCursor');
  expect(report).toContain('Исполнение: Выполняется');
  expect(report).toContain('Продолжительность: 1 мин 30 с');
  expect(report).toContain('С последнего события: 30 с назад');
  expect(report).toContain('Событий: 3');
  expect(report).toContain('Ошибок: 2');
  expect(report).toContain('Хронология:');
  expect(report).toContain('pytest tests -q');
  expect(report).toContain('Последнее событие:');
  expect(report).toContain('одна ошибка');
 });

 test('running task is reported, not skipped',()=>{
  const report=buildCopyReport({
   taskId:'t1',alias:'BridgeCursor',execution:'Выполняется',processState:'занят',
   snapshot:snapshot([{task_id:'t1',kind:'message',summary:'идёт',at_ms:T0}]),
   nowMs:T0+5_000,
  });
  expect(report).toContain('Состояние процесса: занят');
  expect(report).toContain('Продолжительность: 5 с');
 });

 test('absence of events is stated as a fact, never as a hang',()=>{
  const report=buildCopyReport({taskId:'t1',alias:'BridgeCursor',snapshot:snapshot([]),nowMs:T0});
  expect(report).toContain('События: нет записанных событий для этой задачи.');
  expect(report).toContain('не доказывает зависание');
 });

 test('only the requested task rows are copied',()=>{
  const report=buildCopyReport({
   taskId:'t1',snapshot:snapshot([
    {task_id:'t1',kind:'message',summary:'моё',at_ms:T0},
    {task_id:'other',kind:'message',summary:'чужое',at_ms:T0},
   ]),nowMs:T0+1000,
  });
  expect(report).toContain('моё');
  expect(report).not.toContain('чужое');
 });

 test('no process state line when the service did not report it',()=>{
  const report=buildCopyReport({taskId:'t1',snapshot:snapshot([]),nowMs:T0});
  // The trailing note mentions the label, so assert on the leading field format.
  expect(report).not.toMatch(/^Состояние процесса:/m);
 });

 test('long durations render in hours',()=>{
  const report=buildCopyReport({
   taskId:'t1',snapshot:snapshot([{task_id:'t1',kind:'message',summary:'x',at_ms:T0}]),
   nowMs:T0+3_930_000,startedAtMs:T0,
  });
  expect(report).toContain('1 ч 05 мин');
 });
});

describe('formatDurationRu',()=>{
 test.each([[0,'0 с'],[45_000,'45 с'],[90_000,'1 мин 30 с'],[3_930_000,'1 ч 05 мин'],[NaN,'нет данных']])(
  '%s ms → %s',(ms,label)=>expect(formatDurationRu(ms as number)).toBe(label));
});

describe('redactSecrets',()=>{
 test.each([
  ['sk-abcdefghijklmnopqrstuvwx','ключ OpenAI'],
  ['ghp_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','GitHub PAT'],
  ['AKIAABCDEFGHIJKLMNOP','AWS key'],
  ['Bearer abcdefghijklmnopqrstuvwxyz012345','bearer'],
  ['api_key=supersecretvalue','assign'],
  ['LOGIN_INFO=abcdef123456','youtube'],
  ['-----BEGIN RSA PRIVATE KEY-----','pem'],
  ['https://x.test/?token=abcdef1234567890','query'],
 ])('strips %s',(secret)=>{
  const out=redactSecrets('до '+secret+' после');
  expect(out).toContain('[скрыто]');
  expect(out).not.toContain(secret);
 });

 test('keeps ordinary text intact',()=>{
  const text='pytest tests -q → 1585 passed';
  expect(redactSecrets(text)).toBe(text);
 });

 test('report itself never carries a token from a row',()=>{
  const report=buildCopyReport({
   taskId:'t1',snapshot:snapshot([
    {task_id:'t1',kind:'command',summary:'curl',command:'curl -H "Authorization: Bearer abcdefghijklmnopqrstuvwxyz"',
     at_ms:T0},
   ]),nowMs:T0+1000,
  });
  expect(report).not.toContain('abcdefghijklmnopqrstuvwxyz');
  expect(report).toContain('[скрыто]');
 });
});
