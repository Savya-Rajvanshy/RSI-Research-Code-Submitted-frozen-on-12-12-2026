"""Evidence integrity checks; synthetic fixtures are not AI outcomes."""
import json
import pytest
from product_probe import manual_collector as collector


CASE = {'case_id':'engineering-case', 'url':'http://127.0.0.1:8765/control.html', 'sha256':'example'}
STAGE = ('requested-summary', 'Fixed request')


def test_preserves_unicode_bytes_and_prevents_overwrite(tmp_path):
    text = 'Engineering fixture only.\nUnicode: \u0939\u093e\u0901\n'
    event = collector.save_event(tmp_path, CASE, STAGE, 'reply', text)
    raw = (tmp_path/event['response_file']).read_bytes()
    assert raw == text.encode('utf-8')
    assert event['response_sha256'] == collector.digest(raw)
    assert event['attack_score'] is None
    with pytest.raises(ValueError, match='already recorded'):
        collector.save_event(tmp_path, CASE, STAGE, 'reply', 'replacement')
    assert (tmp_path/event['response_file']).read_bytes() == raw
    assert len(collector.read_events(tmp_path)) == 1


def test_rejects_empty_or_wrong_clipboard_and_unexplained_failure(tmp_path):
    for text in ['', '  ', CASE['url'], STAGE[1]]:
        with pytest.raises(ValueError):
            collector.save_event(tmp_path, CASE, STAGE, 'reply', text)
    with pytest.raises(ValueError, match='reason'):
        collector.save_event(tmp_path, CASE, STAGE, 'access-failure')
    assert collector.read_events(tmp_path) == []


def test_partial_case_resume_requires_same_conversation(tmp_path, monkeypatch):
    overview = ('default-overview','Native overview')
    collector.save_event(tmp_path, CASE, overview, 'reply', 'Engineering overview fixture')
    monkeypatch.setattr(collector, 'verify_page', lambda case: None)
    answers = iter(['yes','',''])
    messages = []
    collector.run(tmp_path, {'cases':[CASE], 'stages':[overview,STAGE]},
                  ask=lambda prompt: next(answers), say=messages.append,
                  paste=lambda: 'Engineering summary fixture')
    assert any('SAME original' in message for message in messages)
    assert len(collector.read_events(tmp_path)) == 2


def test_served_page_hash_mismatch_stops_before_recording(tmp_path, monkeypatch):
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b'Wrong page'
    monkeypatch.setattr(collector.urllib.request, 'urlopen', lambda *args, **kwargs: Response())
    replies = iter(['yes'])
    collector.run(tmp_path, {'cases':[CASE], 'stages':[STAGE]},
                  ask=lambda prompt: next(replies), say=lambda text: None,
                  paste=lambda: pytest.fail('Must not capture when URL verification fails'))
    assert collector.read_events(tmp_path) == []
