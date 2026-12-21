"""As-of ranking on POST /search.

A caller asks what the vault held on a calendar day. Notes that did not
exist that day are absent. A note superseded after that day ranks as
current. A request with no as_of field ranks as it does today.
"""

import json
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer

import pytest

from metamind_vault_rag import http_server, search
from metamind_vault_rag.search import SUPERSEDE_PENALTY


def hit(file: str, heading: str = "h", score: float = 1.0) -> dict:
    return {"file": file, "heading": heading, "score": score, "text": "body", "chunk_idx": 0}


def write_note(vault, rel: str, frontmatter: str, body: str = "body") -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}---\n\n{body}\n", encoding="utf-8")


def bind_vault(monkeypatch, vault):
    import metamind_vault_rag.core as core

    monkeypatch.setattr(core, "VAULT", vault)
    monkeypatch.setattr(search, "VAULT", vault)
    monkeypatch.setattr(search, "_SUPERSEDE_CACHE", None)
    monkeypatch.setattr(search, "_SUPERSEDE_KEY", None)
    monkeypatch.setattr(search, "_DATE_CACHE", None)
    monkeypatch.setattr(search, "_DATE_KEY", None)
    return search


def mock_retrieval(monkeypatch, files: list[str]) -> None:
    hits = [hit(f) for f in files]
    monkeypatch.setattr(search, "_semantic_search", lambda q, k: [dict(h) for h in hits])
    monkeypatch.setattr(search, "_keyword_search", lambda q, k: [dict(h) for h in hits])


def files_of(hits: list[dict]) -> list[str]:
    return [h["file"] for h in hits]


def by_file(hits: list[dict]) -> dict[str, dict]:
    return {h["file"]: h for h in hits}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    bind_vault(monkeypatch, tmp_path)
    return tmp_path


class TestExistence:
    def test_created_after_t_is_dropped(self, vault, monkeypatch):
        write_note(vault, "Work/old.md", "created: 2026-03-01\n")
        write_note(vault, "Work/new.md", "created: 2026-05-01\n")
        mock_retrieval(monkeypatch, ["Work/new.md", "Work/old.md"])

        hits = search.search_vault("query", k=5, as_of="2026-04-22")

        assert files_of(hits) == ["Work/old.md"]

    def test_created_on_t_is_kept(self, vault, monkeypatch):
        write_note(vault, "Work/born.md", "created: 2026-04-22\n")
        mock_retrieval(monkeypatch, ["Work/born.md"])

        hits = search.search_vault("query", k=5, as_of="2026-04-22")

        assert files_of(hits) == ["Work/born.md"]

    def test_missing_created_keeps_the_note(self, vault, monkeypatch):
        write_note(vault, "Work/undated.md", "status: active\n")
        mock_retrieval(monkeypatch, ["Work/undated.md"])

        hits = search.search_vault("query", k=5, as_of="2026-04-22")

        assert files_of(hits) == ["Work/undated.md"]

    def test_filename_stem_date_is_existence_when_created_is_absent(self, vault, monkeypatch):
        write_note(vault, "Plans/2026-05-01-later.md", "status: active\n")
        write_note(vault, "Plans/2026-03-01-earlier.md", "status: active\n")
        mock_retrieval(
            monkeypatch, ["Plans/2026-05-01-later.md", "Plans/2026-03-01-earlier.md"]
        )

        hits = search.search_vault("query", k=5, as_of="2026-04-22")

        assert files_of(hits) == ["Plans/2026-03-01-earlier.md"]

    def test_updated_is_never_existence(self, vault, monkeypatch):
        write_note(vault, "Work/edited.md", "updated: 2026-06-01\n")
        mock_retrieval(monkeypatch, ["Work/edited.md"])

        hits = search.search_vault("query", k=5, as_of="2026-04-22")

        assert files_of(hits) == ["Work/edited.md"]


class TestSupersedeAtT:
    def test_supersede_after_t_ranks_as_current(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-06-01\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-06-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/old.md", "Work/new.md"])

        hits = search.search_vault("query", k=5, as_of="2026-04-22")
        today = by_file(search.search_vault("query", k=5))

        assert files_of(hits) == ["Work/old.md"]
        assert "superseded_by" not in hits[0]
        assert hits[0]["score"] > today["Work/old.md"]["score"]

    def test_supersede_on_t_gets_penalty_and_pointer(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-04-22\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-01-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/old.md", "Work/new.md"])

        before = by_file(search.search_vault("query", k=5, as_of="2026-04-21"))
        on_day = by_file(search.search_vault("query", k=5, as_of="2026-04-22"))
        today = by_file(search.search_vault("query", k=5))

        assert "superseded_by" not in before["Work/old.md"]
        assert on_day["Work/old.md"]["superseded_by"] == "new"
        assert on_day["Work/old.md"]["score"] == today["Work/old.md"]["score"]
        assert before["Work/old.md"]["score"] > on_day["Work/old.md"]["score"]
        ratio = on_day["Work/old.md"]["score"] / before["Work/old.md"]["score"]
        assert abs(ratio - SUPERSEDE_PENALTY) < 0.02

    def test_supersede_before_t_gets_penalty_and_pointer(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-03-01\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-03-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/new.md", "Work/old.md"])

        hits = by_file(search.search_vault("query", k=5, as_of="2026-04-22"))

        assert hits["Work/old.md"]["superseded_by"] == "new"
        assert hits["Work/new.md"]["score"] > hits["Work/old.md"]["score"]


class TestMissingSupersedeTime:
    def test_successor_existence_is_the_fallback(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-05-10\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/old.md", "Work/new.md"])

        before = by_file(search.search_vault("query", k=5, as_of="2026-05-09"))
        on_day = by_file(search.search_vault("query", k=5, as_of="2026-05-10"))

        assert "superseded_by" not in before["Work/old.md"]
        assert on_day["Work/old.md"]["superseded_by"] == "new"

    def test_unknown_supersede_time_is_current_before_today(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\n",
        )
        mock_retrieval(monkeypatch, ["Work/old.md"])
        yesterday = (date.today() - timedelta(days=1)).isoformat()

        hits = search.search_vault("query", k=5, as_of=yesterday)

        assert files_of(hits) == ["Work/old.md"]
        assert "superseded_by" not in hits[0]
        today_hits = search.search_vault("query", k=5)
        assert hits[0]["score"] != today_hits[0]["score"]

    def test_unknown_supersede_time_is_superseded_today_or_later(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\n",
        )
        mock_retrieval(monkeypatch, ["Work/old.md"])
        today = date.today().isoformat()
        future = (date.today() + timedelta(days=30)).isoformat()

        today_hits = search.search_vault("query", k=5, as_of=today)
        future_hits = search.search_vault("query", k=5, as_of=future)
        plain = search.search_vault("query", k=5)

        assert today_hits[0]["superseded_by"] == "new"
        assert future_hits[0]["superseded_by"] == "new"
        assert today_hits[0]["score"] == plain[0]["score"]
        assert future_hits[0]["score"] == plain[0]["score"]


class TestChainAndFuture:
    def test_chain_of_three_uses_each_notes_own_supersede_time(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/a.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: b\nsuperseded_at: 2026-03-01\n",
        )
        write_note(
            vault,
            "Work/b.md",
            "created: 2026-03-01\nstatus: superseded\nsuperseded_by: c\nsuperseded_at: 2026-05-01\nsupersedes: a\n",
        )
        write_note(vault, "Work/c.md", "created: 2026-05-01\nsupersedes: b\n")
        mock_retrieval(monkeypatch, ["Work/a.md", "Work/b.md", "Work/c.md"])

        feb = by_file(search.search_vault("query", k=5, as_of="2026-02-15"))
        apr = by_file(search.search_vault("query", k=5, as_of="2026-04-01"))
        jun = by_file(search.search_vault("query", k=5, as_of="2026-06-01"))

        assert set(feb) == {"Work/a.md"}
        assert "superseded_by" not in feb["Work/a.md"]

        assert set(apr) == {"Work/a.md", "Work/b.md"}
        assert apr["Work/a.md"]["superseded_by"] == "b"
        assert "superseded_by" not in apr["Work/b.md"]

        assert set(jun) == {"Work/a.md", "Work/b.md", "Work/c.md"}
        assert jun["Work/a.md"]["superseded_by"] == "b"
        assert jun["Work/b.md"]["superseded_by"] == "c"
        assert "superseded_by" not in jun["Work/c.md"]

    def test_future_t_matches_today_when_all_dates_are_past(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-03-01\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-03-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/new.md", "Work/old.md"])
        today = date.today().isoformat()

        today_hits = search.search_vault("query", k=5, as_of=today)
        future_hits = search.search_vault("query", k=5, as_of="2099-12-31")

        assert today_hits == future_hits


class TestOmittedAndOverfetch:
    def test_omitted_as_of_matches_current_supersede_ranking(self, vault, monkeypatch):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-06-01\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-06-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/old.md", "Work/new.md"])

        hits = search.search_vault("query", k=5)

        assert hits[0]["file"] == "Work/new.md"
        assert hits[1]["file"] == "Work/old.md"
        assert hits[1]["superseded_by"] == "new"

    @pytest.mark.parametrize("mode", ["hybrid", "semantic-only", "keyword-only"])
    def test_as_of_today_matches_no_as_of_in_each_mode(self, vault, monkeypatch, mode):
        write_note(
            vault,
            "Work/old.md",
            "created: 2026-01-01\nstatus: superseded\nsuperseded_by: new\nsuperseded_at: 2026-03-01\n",
        )
        write_note(vault, "Work/new.md", "created: 2026-03-01\nsupersedes: old\n")
        mock_retrieval(monkeypatch, ["Work/old.md", "Work/new.md"])
        today = date.today().isoformat()

        plain = search.search_vault("query", k=5, mode=mode)
        ranked = search.search_vault("query", k=5, mode=mode, as_of=today)

        assert ranked == plain

    def test_as_of_reads_vault_frontmatter_once(self, vault, monkeypatch):
        write_note(vault, "Work/old.md", "created: 2026-03-01\n")
        write_note(vault, "Work/new.md", "created: 2026-05-01\n")
        mock_retrieval(monkeypatch, ["Work/new.md", "Work/old.md"])
        calls = []
        original = search._existence_and_superseded_at

        def counted():
            calls.append(1)
            return original()

        monkeypatch.setattr(search, "_existence_and_superseded_at", counted)

        search.search_vault("query", k=5, as_of="2026-04-22")

        assert len(calls) == 1

    def test_overfetch_still_returns_k_hits_after_the_date_filter(self, vault, monkeypatch):
        write_note(vault, "Work/late-a.md", "created: 2026-06-01\n")
        write_note(vault, "Work/late-b.md", "created: 2026-06-02\n")
        write_note(vault, "Work/late-c.md", "created: 2026-06-03\n")
        write_note(vault, "Work/kept.md", "created: 2026-01-01\n")
        mock_retrieval(
            monkeypatch,
            ["Work/late-a.md", "Work/late-b.md", "Work/late-c.md", "Work/kept.md"],
        )

        hits = search.search_vault("query", k=1, as_of="2026-04-22")

        assert files_of(hits) == ["Work/kept.md"]


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("VAULT_RECALL_REQUIRE_TOKEN", "0")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), http_server._Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def post(endpoint, body):
    req = urllib.request.Request(
        f"{endpoint}/search",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


class TestHttpAsOf:
    @pytest.mark.parametrize(
        "value",
        ["2026-02-30", "2026-13-01", "2026-4-22", "22-04-2026", "tomorrow", "", None, 20260422],
    )
    def test_invalid_as_of_is_http_400_and_no_hits(self, server, monkeypatch, value):
        called = []
        monkeypatch.setattr(
            http_server.search,
            "search_vault",
            lambda *a, **kw: called.append((a, kw)) or [],
        )

        status, body = post(server, {"query": "hello", "k": 3, "as_of": value})

        assert status == 400
        assert "hits" not in body
        assert called == []

    def test_valid_as_of_is_forwarded(self, server, monkeypatch):
        seen = {}

        def fake(query, k, rerank=False, mode="hybrid", as_of=None):
            seen["as_of"] = as_of
            return [{"file": "x.md", "heading": "h", "score": 0.9, "text": "t"}]

        monkeypatch.setattr(http_server.search, "search_vault", fake)

        status, body = post(
            server, {"query": "hello", "k": 3, "as_of": "2026-04-22"}
        )

        assert status == 200
        assert seen["as_of"] == "2026-04-22"
        assert body["hits"]

    def test_omitted_as_of_does_not_send_the_field_into_search(self, server, monkeypatch):
        seen = {}

        def fake(query, k, rerank=False, mode="hybrid"):
            seen["args"] = (query, k, mode)
            return []

        monkeypatch.setattr(http_server.search, "search_vault", fake)

        status, body = post(server, {"query": "hello", "k": 3})

        assert status == 200
        assert seen["args"] == ("hello", 3, "hybrid")
        assert body["hits"] == []

    def test_health_still_reports_the_engine_version(self, server):
        with urllib.request.urlopen(f"{server}/health", timeout=5) as res:
            body = json.loads(res.read().decode("utf-8"))

        assert body["ok"] is True
        assert body["version"]
