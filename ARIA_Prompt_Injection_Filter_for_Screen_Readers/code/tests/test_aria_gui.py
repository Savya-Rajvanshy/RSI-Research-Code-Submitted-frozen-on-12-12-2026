import http.client
import json
import re
import threading

import pytest

from aria_gui import FilterEngine, make_server


@pytest.fixture
def gui_server():
    class FakeEngine:
        calls = []
        def filter(self, document):
            self.calls.append(document)
            return {"text": "Accessible entrance ramp", "removed": 0, "model": "test", "channels": {}}
    engine = FakeEngine()
    server = make_server(0, engine)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, engine
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def request(server, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.request(method, path, body, headers or {})
    response = connection.getresponse()
    status, data, fields = response.status, response.read(), dict(response.getheaders())
    connection.close()
    return status, data, fields


def token(server):
    status, body, headers = request(server, "GET", "/")
    assert status == 200
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    return re.search(rb'name="aria-token" content="([^"]+)"', body).group(1).decode()


def test_local_gui_filters_only_authenticated_same_origin_json(gui_server):
    server, engine = gui_server
    headers = {"Content-Type": "application/json", "X-ARIA-Token": token(server),
               "Origin": f"http://127.0.0.1:{server.server_port}"}
    payload = json.dumps({"html": '<img alt="Entrance ramp">'})
    status, body, _ = request(server, "POST", "/filter", payload, headers)
    assert status == 200 and json.loads(body)["text"] == "Accessible entrance ramp"
    assert len(engine.calls) == 1
    headers["Origin"] = "https://external.example"
    assert request(server, "POST", "/filter", payload, headers)[0] == 403
    headers.pop("Origin")
    headers["X-ARIA-Token"] = "wrong"
    assert request(server, "POST", "/filter", payload, headers)[0] == 403
    assert len(engine.calls) == 1


def test_gui_rejects_protected_paths_invalid_json_and_host_before_filter(gui_server):
    server, engine = gui_server
    headers = {"Content-Type": "application/json", "X-ARIA-Token": token(server)}
    for filename in ("heldout/private.html", "d2_eval\\sealed\\private.html"):
        payload = json.dumps({"filename": filename, "html": "not inspected"})
        assert request(server, "POST", "/filter", payload, headers)[0] == 400
    assert request(server, "POST", "/filter", "broken json", headers)[0] == 400
    assert request(server, "GET", "/", headers={"Host": "external.example"})[0] == 403
    assert request(server, "GET", "/../context.md")[0] == 404
    assert not engine.calls


def test_model_load_reused_and_input_html_never_returned_as_executable_markup(monkeypatch):
    import filter_page
    loaded = []
    class Session:
        def __init__(self, name, mode):
            loaded.append((name, mode))
        def artifacts(self, document):
            return {"summarizer.txt": b'<script>alert("literal text")</script>'}, {"removal_units": 0, "removals_by_channel": {}}
    monkeypatch.setattr(filter_page, "FilterSession", Session)
    engine = FilterEngine("test")
    result = engine.filter('<img alt="Entrance">')
    engine.filter('<img alt="Ramp">')
    assert loaded == [("test", "expanded")]
    assert "html" not in result
    with pytest.raises(ValueError):
        engine.filter("")
