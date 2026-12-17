"""B-IMG.7.1: OUTGOING attachments — metadata in the offer, bytes in bounded chunks.

Direction is explicit: these are files the AGENT created and wants returned. Incoming
task images are never echoed (see desktop_service._note_gpt_return_expects).
"""
from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest

from cli_dispatcher import return_attachments as ra
from cli_dispatcher.gpt_return import GptReturnQueue, format_return

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 100
JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 100


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


# ---------------- validation ----------------

def test_png_is_accepted(tmp_path: Path):
    att = ra.load_attachment(_write(tmp_path, 'a.png', PNG))
    assert att.mime == 'image/png'
    assert att.sha256 == hashlib.sha256(PNG).hexdigest()
    assert att.bytes == len(PNG)
    assert att.name.endswith('.png')
    assert Path(att.path).is_file()


def test_jpeg_is_accepted(tmp_path: Path):
    att = ra.load_attachment(_write(tmp_path, 'a.jpg', JPEG))
    assert att.mime == 'image/jpeg'
    assert att.name.endswith('.jpg')


def test_gif_and_text_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match='attachment_not_image'):
        ra.load_attachment(_write(tmp_path, 'a.gif', b'GIF89a' + b'\x00' * 50))
    with pytest.raises(ValueError, match='attachment_not_image'):
        ra.load_attachment(_write(tmp_path, 'a.png', b'plain text pretending'))


def test_missing_and_oversize_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match='attachment_missing'):
        ra.load_attachment(tmp_path / 'nope.png')
    big = _write(tmp_path, 'big.png', b'\x89PNG\r\n\x1a\n' + b'\x00' * ra.MAX_FILE_BYTES)
    with pytest.raises(ValueError, match='attachment_too_large'):
        ra.load_attachment(big)


def test_ten_mib_is_allowed(tmp_path: Path):
    """B-IMG.7.1: the limit rises to 10 MiB — no forced downscaling."""
    size = 4 * 1024 * 1024
    att = ra.load_attachment(_write(tmp_path, 'big.png', b'\x89PNG\r\n\x1a\n' + b'\x00' * (size - 8)))
    assert att.bytes == size
    assert att.parts > 1, 'a multi-MiB image must span several frames'


def test_name_is_sanitised(tmp_path: Path):
    att = ra.load_attachment(_write(tmp_path, '../../evil name$.png', PNG))
    assert '/' not in att.name and '..' not in att.name and ' ' not in att.name


def test_duplicates_collapse(tmp_path: Path):
    a = _write(tmp_path, 'a.png', PNG)
    b = _write(tmp_path, 'b.png', PNG)
    items, refusal = ra.collect_attachments([str(a), str(b)])
    assert refusal == ''
    assert len(items) == 1


def test_count_limit(tmp_path: Path):
    paths = [str(_write(tmp_path, f'{i}.png', PNG + bytes([i]))) for i in range(4)]
    items, refusal = ra.collect_attachments(paths)
    assert items == []
    assert refusal == 'attachment_count_exceeded'


def test_total_size_limit(tmp_path: Path):
    # 3 files × 9 MiB = 27 MiB > 24 MiB cap
    chunk = b'\x89PNG\r\n\x1a\n' + b'\x00' * (9 * 1024 * 1024 - 8)
    paths = [str(_write(tmp_path, f'{i}.png', chunk + bytes([i]))) for i in range(3)]
    items, refusal = ra.collect_attachments(paths)
    assert items == []
    assert refusal == 'attachments_total_too_large'


def test_empty_batch_is_fine(tmp_path: Path):
    items, refusal = ra.collect_attachments([])
    assert items == [] and refusal == ''


# ---------------- chunking ----------------

def test_chunks_cover_the_file_and_match_sha(tmp_path: Path):
    """Reassembled chunks must reproduce the exact bytes and SHA-256."""
    payload = b'\x89PNG\r\n\x1a\n' + bytes(range(256)) * 900     # ~230 KB → several chunks
    att = ra.load_attachment(_write(tmp_path, 'shot.png', payload))
    assert att.parts > 1

    joined = b''
    for index in range(att.parts):
        part = att.chunk(index)
        assert part['total'] == att.parts
        assert part['index'] == index
        joined += base64.b64decode(part['data'])
        assert len(part['data']) < 128_000
    assert joined == payload
    assert hashlib.sha256(joined).hexdigest() == att.sha256


def test_chunk_out_of_range(tmp_path: Path):
    att = ra.load_attachment(_write(tmp_path, 'a.png', PNG))
    with pytest.raises(ValueError, match='attachment_chunk_out_of_range'):
        att.chunk(att.parts)


def test_offer_carries_metadata_only(tmp_path: Path):
    att = ra.load_attachment(_write(tmp_path, 'a.png', PNG))
    meta = ra.wire_payload([att])[0]
    assert set(meta) == {'name', 'mime', 'sha256', 'bytes', 'parts'}
    assert 'data_url' not in meta and 'path' not in meta, 'bytes and paths never ride in the offer'
    assert meta['parts'] == att.parts


# ---------------- outgoing markers ----------------

def test_agent_markers_are_extracted():
    text = 'Готово.\n[[attach: C:\\shots\\a.png]]\nСмотри скриншот.'
    clean, paths = ra.split_outgoing(text)
    assert paths == ['C:\\shots\\a.png']
    assert '[[attach:' not in clean
    assert 'Готово.' in clean and 'Смотри скриншот.' in clean


def test_multiple_markers():
    text = '[[attach: C:\\a.png]]\n[[attach: C:\\b.jpg]]\nИтог'
    clean, paths = ra.split_outgoing(text)
    assert paths == ['C:\\a.png', 'C:\\b.jpg']
    assert clean.strip() == 'Итог'


def test_malformed_marker_is_left_alone():
    text = 'Текст [[attach:]] без пути'
    clean, paths = ra.split_outgoing(text)
    assert paths == []
    assert clean == text


def test_no_markers_is_a_noop():
    clean, paths = ra.split_outgoing('Просто ответ')
    assert clean == 'Просто ответ' and paths == []


# ---------------- task binding ----------------

def test_attachment_stays_with_its_own_item(tmp_path: Path):
    queue = GptReturnQueue(tmp_path / 'ret', extension=True)
    att = ra.load_attachment(_write(tmp_path, 'a.png', PNG))
    first = queue.record_completed_answer(
        project_id='p', chat_id='c', task_id='task-1', alias='Codex',
        gpt_binding='b1', text='первый ответ', attachments=[att])
    second = queue.record_completed_answer(
        project_id='p', chat_id='c', task_id='task-2', alias='Codex',
        gpt_binding='b1', text='второй ответ')

    assert first['attachments'][0]['sha256'] == att.sha256
    assert first['attachment_paths'] == [str(Path(att.path))]
    assert 'attachments' not in second, 'attachment must not leak to another task'


def test_attachment_sha_matches_stored_chunks(tmp_path: Path):
    queue = GptReturnQueue(tmp_path / 'ret', extension=True)
    att = ra.load_attachment(_write(tmp_path, 'a.png', PNG * 40))
    item = queue.record_completed_answer(
        project_id='p', chat_id='c', task_id='t', alias='X', gpt_binding='b',
        text='ok', attachments=[att])
    meta = item['attachments'][0]
    path = Path(item['attachment_paths'][0])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == meta['sha256']


def test_text_only_answer_unchanged(tmp_path: Path):
    queue = GptReturnQueue(tmp_path / 'ret', extension=True)
    item = queue.record_completed_answer(
        project_id='p', chat_id='c', task_id='t', alias='X', gpt_binding='b', text='ok')
    assert 'attachments' not in item
    assert 'attachment_paths' not in item


def test_image_only_answer_gets_a_valid_envelope():
    payload = format_return(project_id='p', chat_id='c', task_id='t', alias='X',
                            text='', has_attachments=True)
    assert '<<<BRIDGE_RESULT>>>' in payload and '<<<END_BRIDGE_RESULT>>>' in payload
    with pytest.raises(ValueError):
        format_return(project_id='p', chat_id='c', task_id='t', alias='X', text='')
