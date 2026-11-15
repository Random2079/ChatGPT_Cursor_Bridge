// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {AnalysisPanel} from './AnalysisPanel';
afterEach(cleanup);
const PIN='00000000-0000-4000-8000-000000000001';
const preview={operation_id:'preview-1',pin:PIN,snapshot_id:'synthetic-demo-001',sha256:'a'.repeat(64),
 payload_sha256:'b'.repeat(64),payload:'EXACT SYNTHETIC REQUEST <not html>'};
function backend(offline=false){
 const state:any={transport:offline?'offline':'chrome',readiness:{ready:false,can_confirm:true,send_authorized:false,blockers:[]},
  preview:null,archive:[],busy:false,project_busy:false,default_pin:PIN};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='get_analysis_state')return structuredClone(state);
  if(method==='choose_analysis_file')return {path:'C:/prepared/synthetic.json'};
  if(method==='prepare_analysis'){state.preview=structuredClone(preview);state.preview.pin=args[1];return structuredClone(state);}
  if(method==='request_analysis')return {operation_id:args[0]};
  if(method==='stop_analysis'){state.preview=null;state.busy=false;return {};}
  if(method==='get_analysis_result')return {snapshot_id:preview.snapshot_id,response:'OFFLINE ANSWER'};
  throw Error('Unexpected project/agent RPC: '+method);
 });
 return {state,call};
}
async function prepare(call:any){
 fireEvent.click(await screen.findByText('Выбрать JSON-снимок'));
 await screen.findByText('C:/prepared/synthetic.json');
 fireEvent.click(screen.getByText('Подготовить запрос анализа'));
 await screen.findByLabelText('Точный запрос анализа');
}
test('exact request, snapshot SHA and pin shown; no grant or send before explicit owner action',async()=>{
 const {call}=backend();render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 await prepare(call);
 expect(screen.getByText(preview.sha256)).toBeTruthy();
 expect(screen.getByLabelText('Точный запрос анализа').textContent).toBe(preview.payload);
 expect(screen.getByText(PIN)).toBeTruthy();
 const button=screen.getByText('Разрешить один анализ GPT') as HTMLButtonElement;
 expect(button.disabled).toBe(false);
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
 fireEvent.click(button);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='request_analysis')).toHaveLength(1));
});
test('one explicit offline confirmation, double click cannot create two sends',async()=>{
 const {call}=backend(true);render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 await prepare(call);
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
 const button=screen.getByText('Подтвердить офлайн-анализ');fireEvent.click(button);fireEvent.click(button);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='request_analysis')).toHaveLength(1));
 const request=call.mock.calls.find(c=>c[0]==='request_analysis')!;
 expect(request[1]).toBe('preview-1');expect(request[3]).toBe(PIN);expect(request[4]).toBe(true);
});
test('changed pin, pending and uncertain do not permit confirmation',async()=>{
 const {call,state}=backend(true);state.readiness.blockers=['analysis_sessions_blocked'];state.readiness.can_confirm=false;
 render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);await prepare(call);
 expect(screen.getByText(/Есть pending\/uncertain/)).toBeTruthy();
 expect((screen.getByText('Подтвердить офлайн-анализ') as HTMLButtonElement).disabled).toBe(true);
 fireEvent.change(screen.getByLabelText('GPT pin анализа'),{target:{value:'different-pin'}});
 expect(screen.getByText(/Файл или pin изменён/)).toBeTruthy();
});
test('decline revokes preview; only explicit refresh invokes RO readiness',async()=>{
 const {call}=backend(true);render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 await prepare(call);fireEvent.click(screen.getByText('Отказаться'));
 await waitFor(()=>expect(call.mock.calls.some(c=>c[0]==='stop_analysis'&&c[1]==='preview-1')).toBe(true));
 fireEvent.click(screen.getByText('Проверить подключение GPT'));
 await waitFor(()=>expect(call.mock.calls.some(c=>c[0]==='get_analysis_state'&&c[1]===true)).toBe(true));
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
});
test('Stop targets analysis operation and archived answer is read only',async()=>{
 const {call,state}=backend(true);state.busy=true;state.operation_id='active-analysis';
 state.archive=[{operation_id:'archived',snapshot_id:preview.snapshot_id,state:'complete',transport:'offline'}];
 render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 fireEvent.click(await screen.findByText('Остановить анализ'));
 await waitFor(()=>expect(call.mock.calls.some(c=>c[0]==='stop_analysis'&&c[1]==='active-analysis')).toBe(true));
 fireEvent.click(screen.getByText('Открыть ответ '+preview.snapshot_id));
 expect(await screen.findByLabelText('Ответ исследования')).toHaveProperty('textContent',expect.stringContaining('OFFLINE ANSWER'));
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
});

test('backend disconnect removes stale readiness without retrying any request',async()=>{
 const {call:base,state}=backend(true);state.preview=structuredClone(preview);
 let down=false;
 const call=vi.fn(async(method:string,...args:any[])=>{if(down&&method==='get_analysis_state')throw Error('connection lost');return base(method,...args);});
 render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 const button=await screen.findByText('Подтвердить офлайн-анализ') as HTMLButtonElement;
 expect(button.disabled).toBe(false);down=true;
 await screen.findByText('Связь с Bridge потеряна. Дождитесь восстановления подключения.',{}, {timeout:3000});
 expect(button.disabled).toBe(true);
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
});

test('BTC preview distinguishes unconfirmed candles before any owner consent',async()=>{
 const {call,state}=backend();state.preview={...preview,metadata:{schema:'btc_market_snapshot.v1',cut_time_utc:'2023-11-15T08:00:00Z',
  frames:[{timeframe:'4h',verified:1,unconfirmed:1}]}};
 render(<AnalysisPanel call={call} initialPin={PIN} onClose={()=>{}}/>);
 expect(await screen.findByText('BTCUSDT · искусственные данные · срез 2023-11-15T08:00:00Z')).toBeTruthy();
 expect(screen.getByText('Свечи unconfirmed не подтверждены и не считаются окончательными.')).toBeTruthy();
 expect(call.mock.calls.some(c=>c[0]==='request_analysis')).toBe(false);
});
