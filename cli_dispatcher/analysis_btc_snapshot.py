"""Validate btc_snapshot_export.py v1 output without importing/running TV_Bot."""
import math
import re
from datetime import datetime, timezone

from cli_dispatcher.gpt_analysis import AnalysisBlocked

TIMEFRAMES = {'1m':60, '5m':300, '15m':900, '30m':1800, '1h':3600, '4h':14400, '1d':86400}
NOTICE = ('Срез OHLCV BTCUSDT на cut_time_utc. '
    'В bars только свечи, закрытые по часам и прошедшие явную проверку окончательности. '
    'unconfirmed закрыты по часам, но не проверены. '
    'Формирующаяся свеча и более поздние свечи не входят. '
    'Сделки, результаты и любые поля кроме OHLCV не входят.')
# synthetic — учебный пример экспортёра; tvbot_* — локальный адаптер TV_Bot (без сети).
_SOURCE_RE = re.compile(r'^(?:synthetic|tvbot_[a-z0-9][a-z0-9._-]{0,48})$')


def _require(ok, message):
    if not ok:
        raise AnalysisBlocked('BTC snapshot: ' + message)


def _integer(value):
    return type(value) is int and value >= 0


def _bar(bar, step, cut, verified):
    fields = {'time','close_time','open','high','low','close','volume','verified'}
    if not verified:
        fields.add('verify_note')
    _require(isinstance(bar, dict) and set(bar) == fields, 'неверные поля свечи')
    _require(_integer(bar['time']) and _integer(bar['close_time']), 'время свечи должно быть целыми UTC-секундами')
    _require(bar['close_time'] == bar['time'] + step and bar['close_time'] <= cut, 'свеча не закрыта на границе T')
    _require(bar['verified'] is verified, 'bars и unconfirmed нельзя смешивать')
    values = [bar[k] for k in ('open','high','low','close','volume')]
    try:
        finite = all(type(v) in (int,float) and math.isfinite(v) for v in values)
    except OverflowError:
        finite = False
    _require(finite, 'OHLCV должны быть конечными числами')
    o,h,l,c,v = values
    note = ('off_grid' if bar['time'] % step else
            'ohlc_inconsistent' if h < l or h < max(o,c) or l > min(o,c) else
            'negative_volume' if v < 0 else 'no_finality_mark')
    if verified:
        _require(note == 'no_finality_mark' and min(o,h,l,c) > 0, 'неверные OHLCV или сетка у verified-свечи')
    else:
        _require(bar['verify_note'] == note, 'verify_note не соответствует причине отсутствия проверки')
    return bar['time']


def validate_btc_snapshot(value):
    fields = {'schema','symbol','cut_time_unix','cut_time_utc','source','timeframes','frames','notice'}
    _require(isinstance(value, dict) and set(value) == fields, 'неверные поля верхнего уровня')
    _require(value['schema'] == 'btc_market_snapshot.v1' and value['symbol'] == 'BTCUSDT', 'неподдерживаемая схема или инструмент')
    source = value['source']
    _require(isinstance(source, str) and _SOURCE_RE.fullmatch(source), 'неподдерживаемый source снимка')
    _require(value['notice'] == NOTICE, 'описание контракта v1 изменилось')
    cut = value['cut_time_unix']
    _require(_integer(cut), 'граница T должна быть целыми UTC-секундами')
    try:
        utc = datetime.fromtimestamp(cut, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except (ValueError, OverflowError, OSError) as exc:
        raise AnalysisBlocked('BTC snapshot: неверная граница T') from exc
    _require(value['cut_time_utc'] == utc, 'UTC и unix границы T не совпадают')
    frames, names = value['frames'], value['timeframes']
    _require(isinstance(names,list) and 0 < len(names) <= len(TIMEFRAMES)
        and all(isinstance(n,str) and n in TIMEFRAMES for n in names), 'неизвестные таймфреймы')
    _require(names == sorted(set(names),key=TIMEFRAMES.get), 'порядок или дубли таймфреймов')
    _require(isinstance(frames,list) and len(frames)==len(names), 'frames не соответствуют timeframes')
    counts = []
    verified_total = 0
    for name,frame in zip(names,frames):
        _require(isinstance(frame,dict) and set(frame)=={'timeframe','step_sec','bars','unconfirmed','gaps'}, 'неверная структура frame')
        step = TIMEFRAMES[name]
        _require(frame['timeframe']==name and type(frame['step_sec']) is int and frame['step_sec']==step, 'неверный шаг таймфрейма')
        times=[]
        for key,verified in [('bars',True),('unconfirmed',False)]:
            _require(isinstance(frame[key],list), 'ожидался список свечей')
            series=[_bar(bar,step,cut,verified) for bar in frame[key]]
            _require(series==sorted(set(series)), 'порядок или дубли свечей')
            times.extend(series)
            if verified:
                verified_total += len(series)
        _require(len(times)==len(set(times)), 'одна свеча повторена в bars/unconfirmed')
        grid=sorted(t for t in times if t%step==0)
        expected=[dict(from_open=a,to_open=b,missing=(b-a)//step-1)
                  for a,b in zip(grid,grid[1:]) if b-a>step]
        gaps=frame['gaps']
        _require(isinstance(gaps,list) and all(isinstance(g,dict) and set(g)=={'from_open','to_open','missing'}
            and all(_integer(v) for v in g.values()) for g in gaps), 'неверная структура gaps')
        _require(gaps==expected, 'gaps не соответствуют временной сетке')
        counts.append(dict(timeframe=name,verified=len(frame['bars']),unconfirmed=len(frame['unconfirmed'])))
    return dict(schema=value['schema'],symbol='BTCUSDT',source=source,cut_time_utc=utc,
                verified_total=verified_total,frames=counts)


def snapshot_id_for(source: str, digest: str) -> str:
    """Стабильный ID: synthetic-|tvbot_* + полный SHA-256 исходных байтов."""
    if not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise AnalysisBlocked('BTC snapshot: неверный SHA-256')
    if source == 'synthetic':
        return 'synthetic-' + digest
    if source.startswith('tvbot_'):
        return 'tvbot-' + digest
    raise AnalysisBlocked('BTC snapshot: неподдерживаемый source снимка')


def require_verified_for_send(metadata: dict) -> None:
    """Unconfirmed-only снимки можно прочитать, но нельзя готовить к отправке."""
    if not isinstance(metadata, dict) or metadata.get('schema') != 'btc_market_snapshot.v1':
        return
    if int(metadata.get('verified_total') or 0) < 1:
        raise AnalysisBlocked(
            'BTC snapshot: нет verified-свечей (нужен явный final/sealed в источнике); отправка запрещена')
