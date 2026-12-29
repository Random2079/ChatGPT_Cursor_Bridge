"""Reconcile reviewed observations and render a bounded, local handoff."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess


SECTIONS = (
    "Цель", "Текущий этап", "Реализовано", "Проверено", "Решения",
    "Ограничения", "Блокеры и открытые задачи", "Следующий шаг",
)
AUTHORITIES = {
    "working_copy": {"file", "git", "docs"},
    "committed": {"git"},
    "published": {"remote"},
    "loaded": {"runtime"},
    "accepted": {"owner"},
    "restrictions": {"owner", "diagnostic"},
    "execution": {"result"},
    "delivery": {"receipt"},
    "test": {"test"},
    "archive": {"store"},
}
LABELS = {"verified": "подтверждено", "blocked": "заблокировано", "conflict": "противоречие"}
SECRET_LINE = re.compile(
    r"(?i)(?:\b(?:cookie|set-cookie|blobEncryptionKey|password|passwd|secret|api[-_ ]?key|"
    r"token|access[-_ ]?token|refresh[-_ ]?token|authorization|client[-_ ]?secret)\b[\x60\"']*\s*[:=]|\b(?:bearer|basic)\s+\S+|"
    r"-----BEGIN |\bsk-[a-zA-Z0-9_-]{12,}|\bgh[pousr]_[a-zA-Z0-9]{12,}|\bgithub_pat_[a-zA-Z0-9_]{12,}|"
    r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
)
UUID = re.compile(r"(?i)\b[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")


def redact(text):
    text = re.sub(r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?"
                  r"(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)", "[закрытый ключ скрыт]", text,
                  flags=re.IGNORECASE)
    protected = []
    for line in text.split("\n"):
        if SECRET_LINE.search(line):
            protected.append("[строка скрыта]")
            continue
        line = UUID.sub("[идентификатор скрыт]", line)
        line = re.sub(r"(?i)https?://(?:chatgpt\.com|chat\.openai\.com)/\S+", "[ссылка на чат скрыта]", line)
        line = re.sub(r"(?i)(https?://)[^/\s]+:[^/\s]+@", r"\1[учётные данные скрыты]@", line)
        line = re.sub(r"(?i)([a-z]:[\\/]Users[\\/])[^\\/\s]+", r"\1[профиль]", line)
        protected.append(line)
    return "\n".join(protected)


def classify(observations):
    rows = [dict(item) for item in observations]
    primary = {}
    for row in rows:
        at = datetime.fromisoformat(row["at"])
        if at.tzinfo is None or not row["ref"]:
            raise ValueError("An observation needs an offset and a source reference")
        key = (row["key"], row["scope"])
        if row["kind"] in AUTHORITIES[row["scope"]]:
            primary.setdefault(key, []).append((at, row["text"]))
    for row in rows:
        at = datetime.fromisoformat(row["at"])
        evidence = primary.get((row["key"], row["scope"]), [])
        latest = max((stamp for stamp, _ in evidence), default=None)
        current = {value for stamp, value in evidence if stamp == latest}
        authoritative = row["kind"] in AUTHORITIES[row["scope"]]
        if latest and at < latest and row["text"] not in current:
            row["status"] = "outdated"
        elif authoritative and at == latest and len(current) > 1:
            row["status"] = "conflict"
        elif authoritative:
            row["status"] = "blocked" if row.get("blocked") else "verified"
        elif row["kind"] == "hypothesis":
            row["status"] = "assumed"
        else:
            row["status"] = "reported"
    return rows


def _render_sections(rows, limit, header, line_for, footer=""):
    blocks = {section: [] for section in SECTIONS}

    def format_text():
        return header + "\n\n" + "\n\n".join(
            "## " + section + "\n" + "\n".join(lines or ["- Нет подтверждённых сведений."])
            for section, lines in blocks.items()
        ) + "\n" + footer

    eligible = [row for row in rows if row.get("section") in blocks and row["status"] in LABELS]
    for row in sorted(eligible, key=lambda row: not row.get("required", False)):
        lines = blocks[row["section"]]
        lines.append(line_for(row))
        if len(format_text()) > limit:
            lines.pop()
            if row.get("required"):
                raise ValueError("The required handoff exceeds the agreed size")
    return format_text()


def _finding_line(row):
    prefix = "" if row["status"] == "verified" else f'{LABELS[row["status"]].capitalize()}. '
    return redact(f'- {prefix}{row["text"]} [{row["ref"]}]')


def render(rows, limit=4000):
    return _render_sections(rows, limit, "# Handoff Bridge", _finding_line)


def _stamp(row):
    return datetime.fromisoformat(row["at"])


def render_dated(rows, *, project, formed_at, limit=4000):
    """Render a fresh handoff with dated evidence and a bounded change summary."""
    formed = datetime.fromisoformat(formed_at)
    if formed.tzinfo is None or any(_stamp(row) > formed for row in rows):
        raise ValueError("Formation time must include an offset and follow the observations")
    lifecycle = (
        ("working_copy", "working copy"), ("committed", "local commit"), ("published", "remote"),
        ("loaded", "loaded"), ("accepted", "accepted"),
    )
    fields = []
    for scope, label in lifecycle:
        candidates = [row for row in rows if row["scope"] == scope and row.get("field")]
        latest = max(candidates, key=_stamp, default=None)
        if latest and latest["status"] in LABELS:
            fields.append(f'- {label} · {_finding_line(latest)[2:]} · {latest["at"]}')
        elif latest:
            fields.append(redact(f'- {label} · неизвестно [{latest["ref"]}] · {latest["at"]}'))
        else:
            fields.append(f"- {label} · неизвестно")

    corrections = []
    used = set()
    stale = sorted((row for row in rows if row["status"] == "outdated" and row.get("priority", 0) > 0),
                   key=lambda row: (row["priority"], _stamp(row)), reverse=True)
    for old in stale:
        key = (old["key"], old["scope"])
        if key in used:
            continue
        fresh = max((row for row in rows if (row["key"], row["scope"]) == key and _stamp(row) > _stamp(old)),
                    key=_stamp, default=None)
        if not fresh or fresh["status"] not in ("verified", "blocked"):
            continue
        used.add(key)
        corrections.append(redact(f'- Устарело. {old["text"]} [{old["ref"]}] · {old["at"]} → '
                                  f'{fresh["text"]} [{fresh["ref"]}] · {fresh["at"]}'))
        if len(corrections) == 2:
            break
    header = redact(f"# Handoff · {project}\n\nСформирован {formed_at}") + "\n\n## Состояния\n" + "\n".join(fields)
    footer = "\n## Существенные поправки\n" + "\n".join(corrections) + "\n" if corrections else ""
    text = _render_sections([row for row in rows if not row.get("field")], limit, header,
                            lambda row: f'{_finding_line(row)} · {row["at"]}', footer)
    if len(text) > limit:
        raise ValueError("The dated handoff exceeds the agreed size")
    return text


def _now():
    return datetime.now(timezone.utc).isoformat()


DOC_FILES = {
    "README.md": ("README.md",),
    "plan.md": ("plan.md", "PLAN.md"),
    "MAP.md": ("MAP.md",),
    "DEV_HANDOFF.md": ("DEV_HANDOFF.md", "HANDOFF_CURRENT.md"),
    "ARCHITECTURE.md": ("ARCHITECTURE.md",),
    "AGENTS.md": ("AGENTS.md",),
}
DOC_DIRS = ("docs-local", "docs")


def _project_layout(project):
    """Where this project's Git actually lives. A guess is never a result.

    The registered folder may be a plain workspace whose repository sits one
    level down. Only the project itself and its direct children are inspected:
    no tree walk, no disk scan. Several first-level repositories are reported
    as ambiguous instead of picking one.
    """
    project = Path(project).resolve()
    if (project / ".git").exists():
        return dict(project=project, repo=project, reason="")
    repos = []
    try:
        with os.scandir(project) as entries:
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                child = Path(entry.path)
                if (child / ".git").exists():
                    repos.append(child.resolve())
    except OSError:
        return dict(project=project, repo=None, reason="project_unreadable")
    if len(repos) == 1 and repos[0].is_relative_to(project):
        return dict(project=project, repo=repos[0], reason="")
    if len(repos) > 1:
        return dict(project=project, repo=None, reason="ambiguous_repository")
    return dict(project=project, repo=None, reason="no_repository")


def _doc_candidates(project, name, layout=None):
    """Search order for one document: repository first, then the project root.

    README belongs to the repository; plans and status live either beside it or
    in docs-local/docs. The order is fixed, so the same folder always wins.
    """
    layout = layout or _project_layout(project)
    roots = [layout["repo"], layout["project"]] if layout.get("repo") else [layout["project"]]
    seen, out = set(), []
    for root in roots:
        for folder in ("", *DOC_DIRS):
            base = root / folder if folder else root
            for alias in DOC_FILES.get(name, (name,)):
                path = base / alias
                key = str(path).casefold()
                if key not in seen:
                    seen.add(key)
                    out.append(path)
    return out


def _read_git(project, layout=None):
    layout = layout or _project_layout(project)
    repo = layout.get("repo")
    if repo is None:
        return None

    def run(*args, optional=False):
        response = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if response.returncode:
            if optional:
                return ""
            raise ValueError("Git read failed")
        return response.stdout.strip("\r\n")

    try:
        if Path(run("rev-parse", "--show-toplevel")).resolve() != repo:
            return None
        head = run("rev-parse", "--verify", "HEAD")
        if not re.fullmatch(r"[a-f0-9]{40,64}", head):
            return None
        branch = run("branch", "--show-current")
        status = run("status", "--porcelain=v1", "--untracked-files=normal")
        upstream = run("rev-parse", "--abbrev-ref", "@{upstream}", optional=True)
        cached = run("rev-parse", "@{upstream}", optional=True) if upstream else ""
        if run("rev-parse", "--verify", "HEAD") != head:
            return {"conflict": True}
        return dict(head=head, branch=branch, wip=len(status.splitlines()), upstream=upstream,
                    cached_head=cached, subject=run("log", "-1", "--format=%s"),
                    committed_at=run("log", "-1", "--format=%cs"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _doc_roots(project, layout=None):
    """Legal parents for project documents: project, repository and their docs folders."""
    layout = layout or _project_layout(project)
    roots = [layout["project"]]
    if layout.get("repo"):
        roots.append(layout["repo"])
    allowed = set()
    for root in roots:
        allowed.add(root)
        for folder in DOC_DIRS:
            allowed.add(root / folder)
    return allowed


def _read_doc(project, name, layout=None):
    """Read one project document inside the project's own bounds.

    Every candidate is resolved and must stay inside the project folder; a
    symlinked or escaping path is refused, never followed.
    """
    project = Path(project).resolve()
    for path in _doc_candidates(project, name, layout):
        try:
            resolved = path.resolve()
            # Bounds are checked after resolve: root, repository root and their
            # docs folders only. A symlink out of the project is refused.
            if not resolved.is_relative_to(project):
                continue
            if resolved.parent not in _doc_roots(project, layout):
                continue
            if not resolved.is_file():
                continue
            with resolved.open("rb") as stream:
                text = stream.read(96 * 1024).decode("utf-8-sig", "replace")
                modified = datetime.fromtimestamp(os.fstat(stream.fileno()).st_mtime, timezone.utc).isoformat()
            return text, modified, resolved
        except (OSError, RuntimeError, OverflowError, ValueError):
            continue
    return "", None, None


def _one_line(text, limit=190):
    value = redact(" ".join(text.split())).strip()
    if not value:
        return ""
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _document_marker(text, names, *, limit=190):
    """Value of the first line that *starts* with one of the markers.

    The marker must open the line (after bullets, quotes, emoji or bold), so a
    mention inside prose never becomes the stage. Column, colon and bold forms
    are supported and the value keeps up to ``limit`` characters.
    """
    lowered = [(name.casefold(), name.rstrip(':').casefold()) for name in names]
    for line in str(text or "").splitlines():
        stripped = _strip_bullet(line)
        if "|" in stripped:
            cells = stripped.strip("|").split("|")
            if len(cells) > 1:
                head = cells[0].strip(" *").casefold()
                if any(head == name.casefold() or head == bare for name, bare in lowered):
                    value = _one_line(cells[1].strip(" *"), limit)
                    if value:
                        return value
            continue
        head = re.sub(r"^[^\w\"«]+", "", stripped)
        for name, bare in lowered:
            if head.casefold().startswith(name) or head.casefold().startswith(bare):
                rest = head[len(name):] if head.casefold().startswith(name) else head[len(bare):]
                rest = re.sub(r"^[\s*_`—:–.\-]+", "", rest)
                value = _one_line(re.sub(r"[*`]+", "", rest), limit)
                if value:
                    return value
    return ""


def _strip_bullet(line):
    """Drop quote/bullet prefixes but never the ``**bold**`` asterisks."""
    stripped = line.strip()
    while stripped[:1] in (">", "•"):
        stripped = stripped[1:].strip()
    while stripped.startswith("- "):
        stripped = stripped[2:].strip()
    while stripped.startswith("* ") or stripped.startswith("*\t"):
        stripped = stripped[2:].strip()
    return stripped


def _bold_status(text, *, limit=520):
    """First ``**Обновлено:**``/``**Состояние…**`` line of a document, if any."""
    for line in str(text or "").splitlines():
        stripped = _strip_bullet(line)
        match = re.search(r"\*\*(обновлен\w*|состояни\w*|статус|updated?|state|status)\b[^*]*\*\*\s*[—:-]?\s*(.*)",
                          stripped, re.IGNORECASE)
        if match and match.group(2).strip():
            return _one_line(re.sub(r"[*`]+", "", match.group(2)), limit)
    return ""


def _doc_sections(text, prefix):
    """(heading, non-empty lines) blocks for one heading level, in document order."""
    blocks, current = [], None
    for line in str(text or "").splitlines():
        if line.startswith(prefix):
            current = (line[len(prefix):].strip(), [])
            blocks.append(current)
        elif current is not None:
            current[1].append(line)
    return [(title, [line.strip() for line in lines if line.strip()])
            for title, lines in blocks if title]


def _doc_work(text, *, limit=520):
    """Current work of a handoff document: its live section, never a history one.

    The section title names the work; when its first paragraph only recaps the
    previous step, the paragraph that repeats the title's own token is used.
    """
    for title, lines in _doc_sections(text, "## "):
        low = title.lower()
        if not any(marker in low for marker in ("текущ", "сейчас", "в работе", "current", "следующ")):
            continue
        paragraphs = [line for line in lines
                      if not line.startswith(("- ", "* ", "#", "|", ">", "```", "~~~"))]
        tokens = [token for token in re.findall(r"[\w.\-]{3,}", title) if any(c.isdigit() for c in token)]
        chosen = paragraphs[0] if paragraphs else ""
        # A recap of the previous step is skipped in favour of the paragraph
        # that repeats the stage token from the section title.
        if chosen and re.match(r"(?i)^(ранее|предыдущ|до этого|previously)", chosen.lstrip("*_ ")):
            chosen = next((line for line in paragraphs
                           if any(token in line for token in tokens)), chosen)
        body = _one_line(re.sub(r"^[-*\s]+", "", chosen).replace("**", ""), limit - 60)
        label = re.sub(r"(?i)^(текущая|текущее|current)\s+\w+\s*[—:-]\s*", "", title).strip()
        return f"{label}: {body}" if body and label else (body or title)
    return ""


def _doc_state(text, *, limit=520):
    """Implementation state of a status document.

    The Git line is skipped: Git state already has its own section, and the
    implementation state must not be confused with the agent's own history.
    A status paragraph wins over the first subsection, which may be architecture.
    """
    for line in str(text or "").splitlines():
        stripped = line.lstrip("> -*").strip()
        if stripped.lower().startswith(("состояние", "статус", "state", "status")):
            value = _one_line(re.sub(r"[*`]+", "", stripped), limit)
            if value:
                return value
    bold = _bold_status(text, limit=limit)
    if bold:
        return bold
    for title, lines in _doc_sections(text, "### "):
        body = " ".join(line for line in lines[:4]
                        if not line.lstrip("-* ").startswith(("📍", "Git:", "**Git")))
        return _one_line(f"{title} — {body}" if body else title, limit)
    return ""


STAGE_MARKERS = ("Сейчас:", "Текущий этап:", "Текущее состояние:", "Current stage:",
                 "Ближайший этап:", "Активный этап:")
NEXT_MARKERS = ("Ближайший результат:", "Ближайший шаг", "Следующий шаг", "Next:")


def _stage_rows(plan, status_doc, handoff_doc):
    """Current stage from document texts already in memory. No numbering heuristics.

    plan.md owns the stage and the next result, DEV_HANDOFF.md the live work,
    MAP.md the implementation state. The first row is the stage itself. When a
    project has no ``Сейчас:`` line, the document's own status line is used
    instead of an invented stage.
    """
    rows = []
    stage = _document_marker(plan, STAGE_MARKERS, limit=520) or _bold_status(plan)
    if stage:
        rows.append(("stage", f'Этап по plan.md: {stage}'))
    work = _doc_work(handoff_doc)
    if work:
        rows.append(("stage_work", f'Текущая работа: {work}'))
    state = _doc_state(status_doc)
    if state:
        rows.append(("stage_state", f'Состояние реализации: {state}'))
    return rows


AGENT_INSTRUCTION = (
    "Ты продолжаешь существующую разработку. Сначала восстанови контекст по этому документу, "
    "затем прочитай указанные MAP.md, plan.md и релевантные Skills. Сверь Git HEAD и фактическое "
    "состояние проекта. Не повторяй завершённую работу и не выполняй действия, запрещённые владельцем. "
    "После проверки продолжай с указанного безопасного следующего шага"
)
AGENT_SECTIONS = (
    "Цель проекта и основные требования владельца",
    "Текущее состояние и этап разработки",
    "Реализованные возможности",
    "Важные архитектурные решения и причины их принятия",
    "Ограничения и запреты владельца",
    "Незавершённые задачи и текущие блокеры",
    "Известные ошибки и уже испробованные способы исправления",
    "Следующий безопасный шаг для агента",
)
AGENT_LIMIT = 12000
SOURCE_NAMES = {
    "D1": "README.md", "D2": "plan.md", "D3": "MAP.md", "D4": "DEV_HANDOFF.md",
    "D5": "ARCHITECTURE.md", "D6": "AGENTS.md", "G": "Git", "P": "Production",
    "T": "Bridge activity", "R": "очередь возврата", "O": "каталог проекта",
}
ERROR_MARKERS = (
    "не принят", "не выполнен", "отказ", "tray", "taskkill", "❌",
    "не загружал", "не работает", "заблок",
)
FIX_MARKERS = ("taskkill не применялся", "не применялся")


def _human_day(value):
    if not value:
        return ""
    try:
        if "T" in value:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                return ""
            return stamp.astimezone().strftime("%d.%m.%Y")
        return datetime.strptime(value[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except (TypeError, ValueError, OverflowError):
        return ""


def _plain(text, width=240):
    return _one_line(re.sub(r"[*`]+", "", text), width)


def _current_block(text, limit=40):
    lines = []
    headings = 0
    for line in text.splitlines():
        if line.startswith("### "):
            headings += 1
            if headings > 1:
                break
        lines.append(line)
        if headings == 0 and len(lines) >= limit:
            break
    return "\n".join(lines)


def _paragraphs(text, limit=3, width=280):
    rows = []
    for paragraph in re.split(r"\r?\n[ \t]*\r?\n", text):
        raw = paragraph.strip()
        if not raw or raw.startswith("#") or raw.startswith("|") or raw.startswith("```"):
            continue
        clean = _plain(raw, width)
        if clean and clean[0].isalnum():
            rows.append(clean)
        if len(rows) == limit:
            break
    return rows


def _doc_bullets(text, limit=8, width=240):
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith(("-", "*")):
            continue
        item = _plain(stripped.lstrip("-* "), width)
        if item and item not in rows:
            rows.append(item)
        if len(rows) == limit:
            break
    return rows


def _matching_lines(text, markers, *, limit=6, width=240, head=40):
    found = []
    for line in text.splitlines()[:head]:
        stripped = line.strip()
        if not stripped.startswith(("-", "*", "•")) and not re.match(r"\d+\.", stripped) and "❌" not in stripped:
            continue
        if "скан" in stripped.lower() or stripped.startswith("|"):
            continue
        low = stripped.lower()
        if not any(marker in low for marker in markers):
            continue
        item = _plain(stripped.lstrip("-*•0123456789. "), width)
        if item and item not in found:
            found.append(item)
        if len(found) == limit:
            break
    return found


def _trust(row):
    if row["status"] == "outdated":
        return "Устарело"
    if row["status"] == "conflict":
        return "Противоречие"
    if row["status"] == "blocked":
        return "Заблокировано"
    if row["kind"] in {"git", "runtime", "store", "result", "receipt"}:
        return "Подтверждено"
    if row["kind"] == "docs":
        return "Сообщение документации, сверить"
    if row["status"] == "assumed" or row["kind"] == "hypothesis":
        return "Предположение"
    if row["kind"] == "diagnostic":
        return "Неизвестно" if "неизвест" in row["text"].lower() or "не " in row["text"].lower() else "Диагностика"
    return "Сообщение агента, ещё не проверено"


def _origin(ref):
    if ref in SOURCE_NAMES:
        return SOURCE_NAMES[ref]
    if ref.startswith("C"):
        return "Cursor store"
    return ref


def render_agent(rows, *, project, formed_at, sources, limit=AGENT_LIMIT):
    formed = datetime.fromisoformat(formed_at)
    if formed.tzinfo is None or any(_stamp(row) > formed for row in rows):
        raise ValueError("Formation time must include an offset and follow the observations")
    lifecycle = (
        ("working_copy", "Рабочая копия"), ("committed", "Локальный коммит"), ("published", "Remote"),
        ("loaded", "Загруженный код"), ("accepted", "Приёмка"),
    )
    state_lines = []
    for scope, label in lifecycle:
        candidates = [row for row in rows if row["scope"] == scope and row.get("field")]
        latest = max(candidates, key=_stamp, default=None)
        if latest and latest["status"] in LABELS:
            state_lines.append(redact(f'- {label}: {_trust(latest)} ({_origin(latest["ref"])}). {latest["text"]}'))
        elif latest:
            state_lines.append(redact(f'- {label}: неизвестно ({_origin(latest["ref"])}). {latest["text"]}'))
        else:
            state_lines.append(f"- {label}: неизвестно")

    corrections = []
    used = set()
    stale = sorted((row for row in rows if row["status"] == "outdated" and row.get("priority", 0) > 0),
                   key=lambda row: (row["priority"], _stamp(row)), reverse=True)
    for old in stale:
        key = (old["key"], old["scope"])
        if key in used:
            continue
        fresh = max((row for row in rows if (row["key"], row["scope"]) == key and _stamp(row) > _stamp(old)),
                    key=_stamp, default=None)
        if not fresh or fresh["status"] not in ("verified", "blocked"):
            continue
        used.add(key)
        corrections.append(redact(
            f'- Устарело ({_origin(old["ref"])}): {old["text"]} Актуально ({_origin(fresh["ref"])}): {fresh["text"]}'
        ))
        if len(corrections) == 3:
            break

    blocks = {section: [] for section in AGENT_SECTIONS}
    blocks["Текущее состояние и этап разработки"].extend(state_lines)
    blocks["Текущее состояние и этап разработки"].extend(corrections)
    optional = []
    for row in rows:
        section = row.get("section")
        if section not in blocks or row.get("field"):
            continue
        if row["status"] == "outdated":
            continue
        line = redact(f'- {_trust(row)} ({_origin(row["ref"])}): {row["text"]}')
        if row.get("required"):
            blocks[section].append(line)
        else:
            optional.append((section, line, row.get("priority", 0)))

    def format_text():
        parts = [
            redact(f"# Handoff · {project}"),
            "",
            AGENT_INSTRUCTION,
            "",
            f"Сформирован {_human_day(formed_at) or formed.date().isoformat()}. "
            "Документ направляет агента к проверке текущего состояния. "
            "Рабочая копия, локальный коммит, remote, загруженный код и приёмка — разные факты.",
            "",
            "Перед продолжением прочитай MAP.md, plan.md и релевантные Skills. "
            "Если на этой машине доступна библиотека C:\\Dev\\Skills, начни с SKILLS_MAP.md.",
        ]
        for section in AGENT_SECTIONS:
            lines = blocks[section] or ["- Неизвестно: подтверждённых сведений для этого раздела нет."]
            parts.extend(["", f"## {section}", *lines])
        parts.extend(["", "## Источники"])
        for item in sources:
            day = _human_day(item["observed_at"])
            mark = "доступен" if item["available"] else "недоступен"
            parts.append(redact(f'- {_origin(item["ref"])}: {item["label"]} · {mark}'
                                + (f" · {day}" if day else "")))
        parts.append("- Оригинальные summary Cursor хранятся отдельно; тексты доступны отдельно и в этот handoff не входят.")
        return "\n".join(parts) + "\n"

    for section, line, _priority in sorted(optional, key=lambda item: -item[2]):
        blocks[section].append(line)
        if len(format_text()) > limit:
            blocks[section].pop()
    text = format_text()
    if len(text) > limit:
        raise ValueError("The agent handoff exceeds the agreed size")
    return text


def prepare_project_handoff(project, *, inputs, production_pid=None, cursor_sources=(), notes="",
                            observed_at=None, source_health=None, git=None):
    """Turn scoped local observations into an agent-recovery handoff."""
    from cli_dispatcher.context_lifecycle import _RETURN_LABELS, handoff_state

    state = handoff_state(**inputs)
    project = Path(project).resolve()
    layout = _project_layout(project)
    rows = []
    sources = {}
    missing = False
    source_health = source_health or {}

    def source(ref, label, at, available=True):
        sources[ref] = dict(ref=ref, label=label, observed_at=at, available=available)

    def add(key, text, scope, kind, ref, at, section=None, *, field=False, priority=0, required=False,
            blocked=False):
        rows.append(dict(key=key, text=text, scope=scope, kind=kind, ref=ref, at=at, section=section,
                         field=field, priority=priority, required=required, blocked=blocked))

    docs = {}
    for ref, name in (
        ("D1", "README.md"), ("D2", "plan.md"), ("D3", "MAP.md"), ("D4", "DEV_HANDOFF.md"),
        ("D5", "ARCHITECTURE.md"), ("D6", "AGENTS.md"),
    ):
        text, modified, found = _read_doc(project, name, layout)
        at = _now()
        docs[ref] = text, modified, at
        source(ref, found.name if found is not None else name, at, bool(text))
    readme, _, readme_at = docs["D1"]
    plan, _, plan_at = docs["D2"]
    status_doc, _, status_at = docs["D3"]
    architecture, _, architecture_at = docs["D5"]
    agents_doc, _, agents_at = docs["D6"]
    readme_parts = _paragraphs(readme, limit=4)
    goal = readme_parts[0] if readme_parts else ""
    if goal:
        add("goal", goal, "working_copy", "docs", "D1", readme_at,
            "Цель проекта и основные требования владельца", required=True)
        for index, extra in enumerate(readme_parts[1:3], 1):
            low = extra.lower()
            if "→" in extra or low.startswith("подробн") or re.match(r"\d+\.", extra):
                continue
            if not any(token in low for token in ("не подменяет", "статус", "требован", "владел")):
                continue
            add(f"owner_goal_{index}", extra, "working_copy", "docs", "D1", readme_at,
                "Цель проекта и основные требования владельца")
    else:
        add("goal", "Цель в README.md не найдена.", "working_copy", "diagnostic", "D1", readme_at,
            "Цель проекта и основные требования владельца", required=True)
    capabilities = re.search(r"(?ms)^## Что умеет\s*\n(.*?)(?=^#{1,2} |\Z)", readme)
    if capabilities:
        names = [name.strip() for name in re.findall(r"(?m)^\|\s*([^|]+)\|", capabilities[1])
                 if name.strip() != "Возможность" and any(char.isalnum() for char in name)]
        if names:
            add("capabilities", f'Возможности по README: {_one_line(", ".join(names[:7]), 240)}.',
                "working_copy", "docs", "D1", readme_at, "Реализованные возможности", required=True)
    else:
        extras = [item for item in readme_parts[1:3] if "стек" in item.lower() or "python" in item.lower()]
        if extras:
            add("capabilities", extras[0], "working_copy", "docs", "D1", readme_at,
                "Реализованные возможности")
        else:
            add("capabilities", "Таблица возможностей в README не найдена. Сверить реализованное по MAP.md.",
                "working_copy", "diagnostic", "D1", readme_at, "Реализованные возможности")
    # Current stage comes from documents, never from the highest number in them.
    # Project state stays apart from the agent's own history.
    stage_rows = _stage_rows(plan, status_doc, docs["D4"][0])
    stage_refs = {"stage": "D2", "stage_work": "D4", "stage_state": "D3"}
    for key, text in stage_rows:
        ref = stage_refs.get(key, "D2")
        at = {"D4": docs["D4"][2], "D3": status_at}.get(ref, plan_at)
        add(key, text, "working_copy", "docs", ref, at,
            "Текущее состояние и этап разработки", required=True)
    phase = dict(stage_rows).get("stage", "")
    if not phase:
        phase = _document_marker(status_doc, ("Где мы",), limit=700)
        if phase:
            add("phase", f"По документации: {phase}", "working_copy", "docs", "D3", status_at,
                "Текущее состояние и этап разработки", required=True)
        else:
            add("phase", "Этап в plan.md и MAP.md не найден.", "working_copy", "diagnostic", "D2", plan_at,
                "Текущее состояние и этап разработки", required=True)
    plan_focus = _document_marker(plan, NEXT_MARKERS, limit=400)
    focus = plan_focus or _document_marker(status_doc, ("**Фокус**", "Фокус", *NEXT_MARKERS), limit=400)
    if focus:
        ref, at = ("D2", plan_at) if plan_focus else ("D3", status_at)
        add("next", f"План указывает: {focus}. Сверить с подтверждённым состоянием и разрешением владельца.",
            "working_copy", "docs", ref, at, "Следующий безопасный шаг для агента", required=True)
    else:
        add("next", "Ближайший результат в документации не найден. Сначала сверить Git и MAP.md.",
            "working_copy", "diagnostic", "D2", plan_at, "Следующий безопасный шаг для агента", required=True)
    if architecture:
        for index, item in enumerate(_paragraphs(architecture, limit=1), 1):
            add(f"arch_{index}", item, "working_copy", "docs", "D5", architecture_at,
                "Важные архитектурные решения и причины их принятия", required=True)
        handoff_contract = next((item for item in _paragraphs(architecture, limit=12)
                                 if "handoff_recovery" in item.lower() or "подготовить перенос" in item.lower()), "")
        if handoff_contract:
            add("arch_handoff", handoff_contract, "working_copy", "docs", "D5", architecture_at,
                "Важные архитектурные решения и причины их принятия")
    else:
        add("arch", "ARCHITECTURE.md недоступен. Архитектурные решения не подтверждены этим снимком.",
            "working_copy", "diagnostic", "D5", architecture_at,
            "Важные архитектурные решения и причины их принятия", required=True)
    transport = next((item for item in _doc_bullets(agents_doc, limit=8)
                      if "транспорт" in item.lower() or "диспетчер" in item.lower()), "")
    if transport:
        add("arch_agents", transport, "working_copy", "docs", "D6", agents_at,
            "Важные архитектурные решения и причины их принятия")
    if git is None:
        git = _read_git(project, layout)
    git_at = _now()
    repo = layout.get("repo")
    source("G", f'Git: {repo or project} · HEAD, status, локальный ref upstream', git_at, git is not None)
    if git and git.get("conflict"):
        missing = True
        add("tree", "Снимок рабочей копии не согласован.", "working_copy", "git", "G", git_at, field=True)
        add("head", "HEAD изменился во время чтения.", "committed", "git", "G", git_at, field=True)
        add("git_conflict", "Противоречие: HEAD изменился во время чтения. Снимок рабочей копии не согласован.",
            "committed", "git", "G", git_at, "Текущее состояние и этап разработки", required=True)
    elif git:
        sha = git["head"][:12]
        add("tree", f'Записей WIP: {git["wip"]} (папки untracked сгруппированы Git).',
            "working_copy", "git", "G", git_at, field=True)
        branch = _one_line(git["branch"], 65) or "detached HEAD"
        add("head", f'{sha} · {branch}.', "committed", "git", "G", git_at, field=True)
        subject = _one_line(git.get("subject") or "")
        committed = git.get("committed_at") or ""
        if subject:
            dated = f" Дата коммита: {committed}." if committed else ""
            add("subject", f"Последний коммит описан как: {subject}.{dated}",
                "committed", "git", "G", git_at, "Реализованные возможности")
        cached = git["cached_head"]
        if re.fullmatch(r"[a-f0-9]{40,64}", cached):
            add("upstream", f"Локальный ref upstream: {cached[:12]}. Удалённый сервер не опрашивался.",
                "committed", "git", "G", git_at, "Текущее состояние и этап разработки")
        previous, modified, _ = docs["D4"]
        recorded = re.search(r"(?im)^\|\s*HEAD local\s*\|\s*`?([0-9a-f]{7,64})", previous)
        if recorded and modified and modified < git_at and not git["head"].startswith(recorded[1].lower()):
            add("head", f"DEV_HANDOFF фиксировал {recorded[1][:12]}.",
                "committed", "docs", "D4", modified, priority=10)
    else:
        missing = True
        add("tree", "Git рабочей копии не прочитан.", "working_copy", "diagnostic", "G", git_at, field=True)
        add("head", "Локальный коммит не прочитан.", "committed", "diagnostic", "G", git_at, field=True)
        if layout.get("reason") == "ambiguous_repository":
            add("repo_ambiguous", "В папке проекта несколько репозиториев первого уровня: "
                "Git-корень не выбран, угадывание запрещено.",
                "working_copy", "diagnostic", "G", git_at,
                "Текущее состояние и этап разработки", required=True)
        elif layout.get("reason") == "no_repository":
            add("repo_missing", "Репозиторий в папке проекта не найден: Git не подтверждён.",
                "working_copy", "diagnostic", "G", git_at,
                "Текущее состояние и этап разработки", required=True)
    add("remote", "Удалённый сервер не опрашивался.", "published", "diagnostic", "G", git_at, field=True)
    runtime_at = _now()
    source("P", "Production: наблюдение процесса, без проверки загруженной версии", runtime_at,
           type(production_pid) is int)
    add("loaded", "Загруженная ревизия не проверялась.", "loaded", "diagnostic", "P", runtime_at, field=True)
    if type(production_pid) is int and production_pid > 0:
        add("pid", f"PID {production_pid}. Это наблюдение процесса, а не подтверждение загруженной ревизии.",
            "loaded", "runtime", "P", runtime_at, "Текущее состояние и этап разработки")
        previous, modified, _ = docs["D4"]
        old_pid = re.search(r"(?im)^Сейчас:\s*Production\s*\*\*(\d{1,10})\*\*", previous)
        if old_pid and modified and modified < runtime_at and int(old_pid[1]) != production_pid:
            add("pid", f"PID {old_pid[1]}.", "loaded", "docs", "D4", modified, priority=20)
    task_at = datetime.fromisoformat(observed_at).astimezone(timezone.utc).isoformat() if observed_at else _now()
    source("T", "Bridge: multi_agent/results, активные задачи и inbox", task_at, source_health.get("tasks", True))
    source("R", "Bridge: gpt_return/queue.json, отдельно от исполнения", task_at, source_health.get("returns", True))
    source("O", "project_catalog.json: принятая основа проекта", task_at, bool(inputs.get("accepted_id")))
    if inputs.get("accepted_id"):
        accepted = _one_line(str(inputs["accepted_id"]), 40)
        add("accepted", f"Принятая основа работы: {accepted}. Приёмка текущего интерфейса не проверялась.",
            "accepted", "owner", "O", task_at, field=True)
    else:
        add("accepted", "Приёмка не подтверждена каталогом.", "accepted", "diagnostic", "O", task_at, field=True)
    if inputs.get("incomplete") or not source_health.get("tasks", True) or not source_health.get("returns", True):
        add("incomplete", "Снимок Bridge activity неполный: часть записей или живые lane не подтверждены.",
            "execution", "diagnostic", "T", task_at, "Незавершённые задачи и текущие блокеры", required=True)
    diagnostics = inputs.get("diagnostics") or {}
    for index, item in enumerate(diagnostics.get("incomplete_reasons") or [], 1):
        add(f"incomplete_reason_{index}",
            f'Причина неполноты: {_one_line(str(item.get("detail") or item.get("code") or ""), 200)}'
            f' Записей: {item.get("count", 0)}.',
            "execution", "diagnostic", "T", task_at, "Незавершённые задачи и текущие блокеры", required=True)
    for index, item in enumerate(diagnostics.get("warnings") or [], 1):
        add(f"warning_{index}",
            f'Предупреждение: {_one_line(str(item.get("detail") or item.get("code") or ""), 240)}'
            f' Записей: {item.get("count", 0)}.',
            "execution", "diagnostic", "T", task_at, "Незавершённые задачи и текущие блокеры",
            blocked=bool(item.get("risk")))
    open_ids = state["open_ids"]
    latest = state["latest"]
    if latest:
        add("latest", f"Последний сохранённый итог: результат сохранён, исполнение {latest[2]}.",
            "execution", "result", "T", task_at, "Незавершённые задачи и текущие блокеры")
    execution_counts = {}
    delivery_counts = {}
    conflict = False
    rows_by_id = {row["task_id"]: row for row in inputs["result_rows"]}
    for identifier in open_ids:
        row = rows_by_id.get(identifier, {})
        execution = row.get("status") or inputs["lane"].get(identifier) or state["work"].get(identifier)
        if execution:
            execution_counts[execution] = execution_counts.get(execution, 0) + 1
        lane = inputs["lane"].get(identifier)
        if lane == "running" and row.get("status") in ("answered", "sent", "stopped", "failed", "error"):
            conflict = True
            missing = True
        delivery = state["returns"].get(identifier)
        if delivery:
            delivery_counts[delivery] = delivery_counts.get(delivery, 0) + 1
    if conflict:
        add("conflict", "Противоречие: сохранённый итог и live lane одновременно описывают одну работу как завершённую и running.",
            "execution", "result", "T", task_at, "Незавершённые задачи и текущие блокеры", required=True)
    if open_ids:
        add("open", f"Незавершённых записей: {len(open_ids)}. Идентификаторы в основной текст не выводятся.",
            "execution", "result", "T", task_at, "Незавершённые задачи и текущие блокеры", required=True)
        if execution_counts:
            summary = ", ".join(f"{name} — {count}" for name, count in sorted(execution_counts.items()))
            add("exec_group", f"Исполнение по незавершённым записям: {summary}.",
                "execution", "result", "T", task_at, "Незавершённые задачи и текущие блокеры")
        if delivery_counts:
            summary = "; ".join(
                f"{_RETURN_LABELS.get(name, name)} — {count}" for name, count in sorted(delivery_counts.items())
            )
            add("deliv_group", f"Доставка отдельно от исполнения: {summary}.",
                "delivery", "receipt", "R", task_at, "Незавершённые задачи и текущие блокеры", required=True)
    current_map = "\n".join(status_doc.splitlines()[:80])
    current_plan = "\n".join(plan.splitlines()[:80])
    for index, item in enumerate(_matching_lines(current_map + "\n" + current_plan, ("блокер", "не принят"), limit=4, head=80), 1):
        add(f"blocker_{index}", item, "working_copy", "docs", "D3" if item in current_map else "D2",
            status_at if item in current_map else plan_at, "Незавершённые задачи и текущие блокеры")
    for index, item in enumerate(_matching_lines(current_map, ERROR_MARKERS, limit=5, head=80), 1):
        add(f"error_map_{index}", item, "working_copy", "docs", "D3", status_at,
            "Известные ошибки и уже испробованные способы исправления")
    for index, item in enumerate(_matching_lines(current_plan, ERROR_MARKERS, limit=4, head=80), 1):
        add(f"error_plan_{index}", item, "working_copy", "docs", "D2", plan_at,
            "Известные ошибки и уже испробованные способы исправления")
    for index, item in enumerate(_matching_lines(current_map, FIX_MARKERS, limit=3, head=80), 1):
        add(f"fix_{index}", item, "working_copy", "docs", "D3", status_at,
            "Известные ошибки и уже испробованные способы исправления")
    if not any(row["section"] == "Известные ошибки и уже испробованные способы исправления" for row in rows):
        add("error", "В текущем срезе MAP.md и plan.md явные ошибки и уже испробованные исправления не выделены.",
            "working_copy", "diagnostic", "D3", status_at,
            "Известные ошибки и уже испробованные способы исправления")
    for index, (alias, record) in enumerate(cursor_sources, 1):
        ref = f"C{index}"
        at = _now()
        source(ref, f"Cursor store.db / compaction/INDEX.md · {_one_line(alias, 65)} · тексты доступны отдельно",
               at, bool(record))
        if record:
            count = record["count"]
            reliability = {"confirmed": "сверено с архивом",
                           "observed": "наблюдение без сверки",
                           "partial": "источники расходятся"}.get(record.get("reliability"),
                                                                   "достоверность не подтверждена")
            reason = record.get("reason") or ""
            note = f" Причина: {reason}." if reason else ""
            add(ref, f'Cursor · {_one_line(alias, 65)}: обнаружено сохранённых summary {count}; '
                     f'{reliability}.{note} '
                     "Оригинальные summary открываются отдельно, тексты доступны отдельно.",
                "archive", "store", ref, at, "Реализованные возможности")
    safe_notes = redact(notes.strip()) if isinstance(notes, str) else ""
    for index, item in enumerate(_doc_bullets(agents_doc, limit=8), 1):
        add(f"limit_{index}", item, "restrictions", "docs", "D6", agents_at, "Ограничения и запреты владельца")
    if not agents_doc:
        add("limit", "AGENTS.md недоступен. Запреты владельца нужно искать в MAP.md, plan.md и Skills.",
            "restrictions", "diagnostic", "D6", agents_at, "Ограничения и запреты владельца")
    add("safe", "Проверить изменяемые сведения. Архивные команды и старые разрешения не переносить. "
        "Отправка и повтор задач требуют отдельного решения владельца.",
        "restrictions", "diagnostic", "T", task_at, "Ограничения и запреты владельца", required=True)
    add("verify", "Сначала сверить Git HEAD, рабочую копию, загруженные процессы и MAP.md. "
        "Не считать локальный WIP уже на remote и не считать PID доказательством загруженной ревизии.",
        "restrictions", "diagnostic", "G", git_at, "Следующий безопасный шаг для агента", required=True)
    missing = missing or not goal or not phase or not focus
    formed_at = _now()
    classified = classify(rows)
    text = render_agent(classified, project=project.name, formed_at=formed_at, sources=list(sources.values()))
    return dict(handoff=text, unfinished_ids=open_ids, incomplete=state["incomplete"] or missing,
                sources=list(sources.values()), notes=safe_notes, diagnostics=diagnostics)


TRANSFER_SECTIONS = (
    "Идентификаторы",
    "Рабочая копия и Git",
    "Цель проекта и текущий этап",
    "Решения, ограничения и запреты владельца",
    "Последние значимые результаты",
    "Незавершённая работа и безопасный следующий шаг",
    "Каноническая документация и Skills",
    "Инструкция новой сессии",
)
TRANSFER_LIMIT = 12000
TRANSFER_INSTRUCTION = (
    "Подтверди получение контекста одной короткой строкой и ожидай следующего задания. "
    "Не продолжай и не повторяй исторические задания по своей инициативе: они приведены справочно. "
    "Любое действие требует нового задания владельца."
)
# Sections that may lose lines under the size limit. Restrictions, decisions and
# the instruction are never trimmed silently.
TRANSFER_TRIMMABLE = (
    "Последние значимые результаты",
    "Каноническая документация и Skills",
    "Цель проекта и текущий этап",
    "Рабочая копия и Git",
    "Незавершённая работа и безопасный следующий шаг",
)
_TRANSFER_SOURCE = {
    "Цель проекта и текущий этап": ("Цель проекта и основные требования владельца",
                                    "Текущее состояние и этап разработки"),
    "Решения, ограничения и запреты владельца": ("Ограничения и запреты владельца",
                                                "Важные архитектурные решения и причины их принятия"),
    "Последние значимые результаты": ("Реализованные возможности",),
    "Незавершённая работа и безопасный следующий шаг": ("Незавершённые задачи и текущие блокеры",
                                                       "Следующий безопасный шаг для агента"),
}


def _split_sections(text):
    blocks, current = {}, None
    for line in str(text or "").splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            blocks.setdefault(current, [])
        elif current is not None:
            blocks[current].append(line)
    return {name: [line for line in lines if line.strip()] for name, lines in blocks.items()}


def _transfer_body(handoff):
    blocks = _split_sections(handoff)
    body = {}
    for target, names in _TRANSFER_SOURCE.items():
        lines = []
        for name in names:
            for line in blocks.get(name, []):
                if line not in lines:
                    lines.append(line)
        body[target] = lines
    return body


def _redact_keep(text, keep):
    """Redact secrets but preserve the identifiers this transfer must carry."""
    values = [str(item) for item in keep if isinstance(item, str) and item]
    for index, value in enumerate(values):
        text = text.replace(value, f'@@KEEP{index}@@')
    text = redact(text)
    for index, value in enumerate(values):
        text = text.replace(f'@@KEEP{index}@@', value)
    return text


def _excerpt(text, limit):
    value = redact(" ".join(str(text or "").split())).strip()
    if not value:
        return ""
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _session_owned(row, *, agent, project_id, session_id):
    alias = row.get("alias") or ""
    owner_project = row.get("project_id") or ""
    owner_session = row.get("session_id") or ""
    if agent and alias and alias != agent:
        return False
    if project_id and owner_project and owner_project != project_id:
        return False
    if session_id and owner_session and owner_session != session_id:
        return False
    return True


def _session_result_lines(rows, *, agent, project_id, session_id, session_summary=""):
    """Last contentful tasks of the transferred session, marked as reference only."""
    scoped = [row for row in rows or []
              if row.get("status") in ("sent", "answered") and row.get("has_result")
              and _session_owned(row, agent=agent, project_id=project_id, session_id=session_id)]
    scoped.sort(key=lambda row: row.get("stored_at") or 0, reverse=True)
    contentful = [row for row in scoped
                  if str(row.get("text") or "").strip() or str(row.get("request_text") or "").strip()]
    source = contentful[:6] if contentful else scoped[:8]
    recent, seen = [], set()
    for index, row in enumerate(source, 1):
        day = ""
        stored = row.get("stored_at")
        if isinstance(stored, (int, float)) and stored > 0:
            day = datetime.fromtimestamp(stored, timezone.utc).strftime("%d.%m.%Y")
        line = (f'- Результат {index}: исполнение {row["status"]}'
                + (f', сохранён {day}' if day else '')
                + '. Приведён справочно, идентификатор не переносится, повторно не выполнять.')
        request = _excerpt(row.get("request_text") or "", 360)
        answer = _excerpt(row.get("text") or "", 720)
        if request or answer:
            key = (request, answer)
            if key in seen:
                continue
            seen.add(key)
            if request:
                line += f' Задание: {request}.'
            if answer:
                line += f' Ответ: {answer}.'
        recent.append(line)
    summary = _excerpt(session_summary, 1600)
    if summary:
        recent.append('- Сводка Cursor исходной сессии (справочно): ' + summary)
    return recent


def prepare_session_transfer(project, *, inputs, agent='', project_id='', session_id='', model='',
                             mode='', notes='', skills=(), limit=TRANSFER_LIMIT, git=None,
                             production_pid=None, cursor_sources=(), source_health=None, handoff=None,
                             session_summary=''):
    """Compact transfer text for a new ACP session. Reuses the M4 handoff.

    The manual M4 handoff stays unchanged. Nothing here creates or replaces a
    session, sends a prompt or touches a queue. Pass ``handoff`` to reuse an
    already prepared M4 document instead of reading the project again.
    """
    project = Path(project)
    if not isinstance(limit, int) or limit < 200:
        raise ValueError('Лимит передачи слишком мал')
    if handoff is None:
        handoff = prepare_project_handoff(
            project, inputs=inputs, production_pid=production_pid, cursor_sources=cursor_sources,
            notes=notes, source_health=source_health, git=git)
    tree = git if git is not None else _read_git(project)
    unavailable = [item for item in handoff['sources'] if not item.get('available')]
    incomplete = bool(handoff['incomplete'])
    detail = ''
    if any(item.get('ref') == 'D6' for item in unavailable):
        incomplete = True
        detail = 'AGENTS.md недоступен: запреты владельца не подтверждены этим снимком.'
    body = _transfer_body(handoff['handoff'])
    phase = [line for line in body.get('Цель проекта и текущий этап', [])
             if not line.startswith(('- Рабочая копия:', '- Локальный коммит:', '- Remote:',
                                     '- Загруженный код:'))]
    # The stage survives trimming: it goes first, so the size limit drops the
    # background lines of this section before it drops the current stage.
    stage_keys = ('Этап по plan.md:', 'Текущая работа:', 'Состояние реализации:')
    phase = ([line for line in phase if any(key in line for key in stage_keys)]
             + [line for line in phase if not any(key in line for key in stage_keys)])
    body['Цель проекта и текущий этап'] = phase
    safe_notes = handoff.get('notes') or ''
    owner_lines = [f'- Заметки владельца: {safe_notes}' if safe_notes
                   else '- Дополнительных заметок владельца нет.']
    for line in body.get('Решения, ограничения и запреты владельца', []):
        if line not in owner_lines:
            owner_lines.append(line)
    body['Решения, ограничения и запреты владельца'] = owner_lines

    identifiers = [f'- Агент: {agent or "неизвестно"}', f'- Проект: {project_id or "неизвестно"}',
                   f'- Исходная сессия ACP: {session_id or "неизвестно"}',
                   f'- Модель: {model or "неизвестно"}', f'- Режим: {mode or "неизвестно"}']
    working = [f'- Рабочая папка: {project}']
    if tree and not tree.get('conflict'):
        working.append(f'- HEAD: {tree["head"][:12]} · {_one_line(tree["branch"], 65) or "detached HEAD"}')
        working.append(f'- Записей WIP: {tree["wip"]} (папки untracked сгруппированы Git).')
        if tree.get('upstream'):
            working.append(f'- Upstream: {_one_line(tree["upstream"], 120)}. Удалённый сервер не опрашивался.')
    else:
        working.append('- Git рабочей копии не прочитан: HEAD, ветка и WIP не подтверждены.')
    body['Идентификаторы'] = identifiers
    body['Рабочая копия и Git'] = working
    recent = _session_result_lines(
        inputs.get('result_rows') or [], agent=agent, project_id=project_id,
        session_id=session_id, session_summary=session_summary)
    if not recent:
        recent.append('- Сохранённых завершённых результатов в этом снимке нет.')
    recent.extend(body.get('Последние значимые результаты') or [])
    body['Последние значимые результаты'] = recent
    body['Каноническая документация и Skills'] = [
        '- MAP.md — фактическое состояние; plan.md — этапы; ARCHITECTURE.md — контракты; '
        'DEV_HANDOFF.md — передача; AGENTS.md — правила.',
        '- Skills: ' + (', '.join(skills) if skills else 'не указаны') + '.',
    ]
    body['Инструкция новой сессии'] = [TRANSFER_INSTRUCTION]

    def render():
        parts = [f"# Передача контекста · {agent or project.name}", "",
                 "Компактная передача для новой ACP-сессии. Исторические задачи и результаты "
                 "приведены справочно.", ""]
        for name in TRANSFER_SECTIONS:
            lines = body.get(name) or ['- Нет подтверждённых сведений.']
            parts.extend([f"## {name}", *lines, ""])
        return _redact_keep("\n".join(parts).rstrip() + "\n",
                            (agent, project_id, session_id, model, str(project)))

    for name in TRANSFER_TRIMMABLE:
        while len(render()) > limit and len(body.get(name) or []) > 1:
            body[name].pop()
    text = render()
    if len(text) > limit:
        return dict(transfer='', incomplete=True, detail=f'Передача не уложилась в лимит {limit} символов',
                    handoff=handoff['handoff'], sources=handoff['sources'],
                    unfinished_ids=handoff['unfinished_ids'], notes=safe_notes)
    return dict(transfer=text, incomplete=incomplete, detail=detail, handoff=handoff['handoff'],
                sources=handoff['sources'], unfinished_ids=handoff['unfinished_ids'], notes=safe_notes)
