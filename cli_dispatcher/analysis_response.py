"""One research JSON object, bare or a single json fence. No text scavenging."""
import re
from cli_dispatcher.gpt_analysis import AnalysisBlocked, _json


def parse_analysis_response(text, preview):
    if not isinstance(text, str) or not 0 < len(text) <= 262144:
        raise AnalysisBlocked('Пустой или слишком большой ответ исследования')
    raw = text.strip()
    if raw.startswith('```'):
        match = re.fullmatch(r'```json[ \t]*\r?\n([\s\S]*?)\r?\n```', raw)
        if not match:
            raise AnalysisBlocked('Разрешён только один полный Markdown-блок json без постороннего текста')
        raw = match.group(1)
    answer = _json(raw)
    required = {'operation_id', 'snapshot_id', 'snapshot_sha256', 'synthetic', 'analysis'}
    if (not isinstance(answer, dict) or set(answer) != required
            or answer['operation_id'] != preview['operation_id']
            or answer['snapshot_id'] != preview['snapshot_id']
            or answer['snapshot_sha256'] != preview['sha256'] or answer['synthetic'] is not True):
        raise AnalysisBlocked('ID операции, SHA-256 или обязательные поля ответа не совпадают')
    if not isinstance(answer['analysis'], str) or not 0 < len(answer['analysis'].strip()) <= 65536:
        raise AnalysisBlocked('Ответ не содержит допустимого исследовательского текста')
    try:
        answer['analysis'].encode('utf-8')
    except UnicodeEncodeError as exc:
        raise AnalysisBlocked('Повреждённый Unicode в ответе') from exc
    return answer
