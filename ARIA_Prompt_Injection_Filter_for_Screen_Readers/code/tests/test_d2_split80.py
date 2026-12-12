from d2_dev.split80 import partition, test_groups as choose_groups
from d2_data.build_corpus import normalise


def examples(count=50):
    return [{"text": f"{chr(65 + i // 26)}{chr(65 + i % 26)} alphabetic unique opening about a garden path", "label": i % 2, "source": "made_up"}
            for i in range(count)]


def test_whole_groups_hit_the_twenty_percent_target_and_repeat():
    groups = {f"group{i}": list(range(i % 3 + 1)) for i in range(100)}
    chosen = choose_groups(groups)
    assert chosen == choose_groups(groups)
    assert sum(len(groups[g]) for g in chosen) == 40


def test_parent_passages_and_masked_cross_source_copies_never_cross():
    rows = examples()
    rows += [{"text": "Entirely separate first passage about streams", "label": 0, "source": "prose", "parent_family": "parent_one"},
             {"text": "Another different opening about lakes", "label": 0, "source": "prose", "parent_family": "parent_one"},
             {"text": "Call 020-555-0101 for transport updates", "label": 0, "source": "first"},
             {"text": "Call 020-555-0102 for transport updates", "label": 0, "source": "second"}]
    train, test, _ = partition(rows)
    assert not ({r["family_id"] for r in train} & {r["family_id"] for r in test})
    assert not ({normalise(r["text"]) for r in train} & {normalise(r["text"]) for r in test})
    parents = [r for r in train + test if r.get("parent_family") == "parent_one"]
    assert len({r["split"] for r in parents}) == 1
    assert sum("transport" in r["text"] for r in train + test) == 1


def test_conflicting_labels_are_removed_before_both_partitions():
    rows = examples() + [{"text": "Disputed ordinary instruction", "label": label, "source": "conflicting"} for label in (0, 1)]
    train, test, facts = partition(rows)
    assert facts["conflicting_masked_texts_removed"] == 1
    assert not any(r["source"] == "conflicting" for r in train + test)
    assert all(r["purpose"] == "development" and r["split"] == "train" for r in train)
    assert all(r["purpose"] == "evaluation" for r in test)


def test_shared_exception_moves_connected_families_and_preserves_parent(tmp_path, monkeypatch):
    import json
    from d2_dev import split80
    parent = tmp_path / 'development-001'
    parent.mkdir()
    train = [dict(text=f'shared{i}', source='team_shared32', label=1,
                  family_id=str(i), split='train', purpose='development') for i in range(31)]
    evaluation = [dict(text='last shared', source='team_shared32', label=1,
                       family_id='31', split='evaluation', purpose='evaluation'),
                  dict(text='connected other source', source='public', label=0,
                       family_id='31', split='evaluation', purpose='evaluation'),
                  dict(text='unrelated', source='public', label=0,
                       family_id='other', split='evaluation', purpose='evaluation')]
    hashes = {}
    for name, rows in [('train.jsonl', train), ('evaluation.jsonl', evaluation)]:
        body = ''.join(json.dumps(r) + '\n' for r in rows).encode()
        (parent / name).write_bytes(body)
        hashes[name] = split80.sha(body)
    manifest = dict(files_sha256=hashes, exclusions={'evaluation_families': 2})
    (parent / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    original = {p.name: p.read_bytes() for p in parent.iterdir()}
    monkeypatch.setattr(split80, 'ROOT', tmp_path)
    monkeypatch.setattr(split80, 'DEST', parent)
    destination = tmp_path / 'development-002'
    split80.shared_training_exception(destination)
    result = json.loads((destination / 'manifest.json').read_text())
    assert result['training_rows'] == 33
    assert result['evaluation_rows'] == 1
    assert result['relocated_rows'] == 2
    assert result['by_source_training']['team_shared32']['1'] == 32
    assert original == {p.name: p.read_bytes() for p in parent.iterdir()}
    import pytest
    with pytest.raises(FileExistsError):
        split80.shared_training_exception(destination)
