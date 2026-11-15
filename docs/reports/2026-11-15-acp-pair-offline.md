# GPT → ACP → GPT, офлайн-слой

Cursor Auto вызван через существующий cursor-dispatch/bridge.py один раз с --model auto
и лимитом 600 секунд. Run 20261115-143052-569aa5b1 завершился timeout/124, stdout пустой,
финальный отчёт исполнителя не получен. Автоматического повтора не было. Частичные
изменения проверены и доработаны координатором; это не live E2E.

Добавлены acp_pair.py и observation_order.py; изменены ACP readiness, DesktopService/RPC,
AutoTransferLivePanel, exact authorization и host gate. Используются прежний pair engine,
GPT CDP transport и существующий ACP client. ACP destination явно acp:bridge, не fake native
Cursor chat. Одно точное разрешение на ограниченную пару, оба journal legs, Stop/revoke,
pin/target/source freshness, denied tools, restart/uncertain/replay guards. В ACP polling
не требуется Cursor CDP. UI возвращает cursor_transport=acp во всех ответах, сохраняет
Stop во время выполнения и не переключается случайно в CDP.

Review исправил: witnesses без привязки к текущему baseline receipt; выпадение самого
unconsumed witness-command из окна; потерю нового задания при reconnect; скрытие Stop
собственным pending journal; стирание source readiness failure старым snapshot; отсутствие
закрытия прежнего CDP engine перед ACP; недостаточно строгие source pin/duplicate checks.

Порядок доказывается видимым saved anchor или persisted exact native ID/hash/role witness
из того же pin и receipt/anchor. Никакого порядка из UUID/read time/неизвестного ID.
Если доказательства нет — ordering_unproven и нет preview/send. Новая baseline не ставится.
Этот слой не может ретроспективно восстановить отсутствующее доказательство старой истории.

Проверки: 201 PASS в расширенном ACP/core/CDP/catalog/closure прогоне; один старый тест
требовал прежнюю подстроку отказа и автоматическое создание CDP lane в ACP. Подстрока
восстановлена; тест теперь проверяет отсутствие CDP-конструкции и сохранность запрета
переключения при инъекции stale uncertain actor. Целевой тест PASS, всего 202 уникальных.
8 host-send-gate PASS с --basetemp=work/acp-route-host-check-20261115; первоначально
системный sandbox TEMP ломал git add внутри fixture. 27 React PASS; production build PASS.
Новые регрессии включают full fake pair, отказ consent, Stop, возврат timeout/uncertain,
tools rejection, missing ordering proof, witness chain/смену boundary, virtualization
самого задания, reconnect незавершённого source, отдельный ACP pin и отсутствие Cursor CDP.

WIP до запуска: work/acp-route-checkpoint/source-before.zip. Все 18 защищённых runtime
JSON и journal SHA совпали с protected.json после изменений. Ни одна реальная отправка,
модельный вызов через Bridge, baseline reset или новый live test не выполнялись.
Единственный разрешённый модельный запуск — сама development session Cursor Auto.
Приложения не перезапускались; commit/push не выполнялись. ACP здесь text-only; live
проверка, а также файловые задачи не заявляются как выполненные.
