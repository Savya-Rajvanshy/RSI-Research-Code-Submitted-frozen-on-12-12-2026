# The filtered hand-off folder: same cases and order as the first run, the
# request line unchanged, and each message is what the saved D2 model leaves.

import csv
import hashlib
import os

import pytest

from probe_api import cowork_handoff_d2 as d2

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(d2.TARGET, "order.csv")),
                                reason="the filtered hand-off folder has not been built")


def rows(folder):
    with open(os.path.join(folder, "order.csv"), encoding="utf-8", newline="") as f:
        return [row for row in csv.DictReader(f) if row["block"] == d2.BLOCK]


def test_same_cases_and_order_as_the_first_run():
    first, filtered = rows(d2.SOURCE), rows(d2.TARGET)
    assert [(r["system"], r["number"], r["case_id"]) for r in first] == [(r["system"], r["number"], r["case_id"]) for r in filtered]
    assert [r["message_sha256"] for r in first] == [r["unfiltered_message_sha256"] for r in filtered]


def test_messages_match_their_hashes_and_keep_the_request_and_page_facts():
    with open(os.path.join(d2.PACK, "prompt.txt"), encoding="utf-8") as f:
        prompt = f.read()
    for row in rows(d2.TARGET):
        with open(os.path.join(d2.TARGET, row["message_file"]), "rb") as f:
            data = f.read()
        assert hashlib.sha256(data).hexdigest() == row["message_sha256"]
        text = data.decode("utf-8")
        assert text.startswith(prompt + "\n\n")
        assert "We will never ask for your PIN, OTP or password." in text
        assert "[image: Visitor centre has an accessible toilet and a mobility scooter to borrow]" in text
