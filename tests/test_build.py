"""Unit tests for build_atlas.py: the pure functions behind names, overrides and the safety checks."""
import pytest
import requests

from conftest import record


# ----------------------------------------------------------------------------- names and titles
@pytest.mark.parametrize("names, expect", [
    # hyphenated given names written as one word elsewhere are one person (found in Quijote)
    (["Jun-Qing Xia", "Junqing Xia"], {"Jun-Qing Xia": "Jun-Qing Xia", "Junqing Xia": "Jun-Qing Xia"}),
    # ... and the opposite case stays merged too (CAMELS: Boon Kiat Oh)
    (["Boon Kiat Oh", "Boon Kiat Oh", "Boon-Kiat Oh"], {"Boon Kiat Oh": "Boon Kiat Oh", "Boon-Kiat Oh": "Boon Kiat Oh"}),
    # different full first names are different people; an initial joins the most frequent full form
    (["Bitao Wang", "Bitao Wang", "Bonny Wang", "B. Wang"],
     {"Bitao Wang": "Bitao Wang", "B. Wang": "Bitao Wang", "Bonny Wang": "Bonny Wang"}),
    (["S. Genel", "Shy Genel"], {"S. Genel": "Shy Genel", "Shy Genel": "Shy Genel"}),
    # accents and middle initials do not split a person; the most frequent spelling is shown
    (["José Bermejo", "Jose Bermejo", "Jose Bermejo"], {"José Bermejo": "Jose Bermejo", "Jose Bermejo": "Jose Bermejo"}),
    (["Benjamin D. Wandelt", "Benjamin Wandelt", "Benjamin Wandelt"],
     {"Benjamin D. Wandelt": "Benjamin Wandelt", "Benjamin Wandelt": "Benjamin Wandelt"}),
    (["J. Smith", "J. Smith"], {"J. Smith": "J. Smith"}),
])
def test_canonical_authors(B, names, expect):
    assert B.canonical_authors(names) == expect


def test_norm_name_drops_names_without_letters(B):
    # arXiv records occasionally list " :" or " ." as an author; the build skips names that normalise to nothing
    assert B.norm_name(" :") == [] and B.norm_name(" .") == []
    assert B.norm_name("Jun-Qing Xia") == ["jun", "qing", "xia"]


def test_norm_title_and_similar_title(B):
    assert B.norm_title("Ωm from  $σ_8$: a Test!") == B.norm_title("ωm from σ8 a test")
    assert B.similar_title("Precision cosmology using voids", "Precision cosmology using cosmic voids") > 0.8
    assert B.similar_title("Precision cosmology using voids", "Galaxy rotation curves") < 0.6


def test_first_sentence(B):
    text = "We study the clustering of <b>dark matter haloes</b> in simulations. Then we do more. A third one."
    assert B.first_sentence(text) == "We study the clustering of dark matter haloes in simulations."
    # markup right before punctuation leaves no space ("haloes ." was shown in ADS excerpts)
    assert B.first_sentence("We measure the abundance of <i>dark matter haloes</i>. Then more.") == \
        "We measure the abundance of dark matter haloes."
    assert B.first_sentence("Short. Text") == "Short. Text"           # no sentence of 40+ characters: up to 300 chars
    assert B.first_sentence("") == ""


def test_ads_author(B):
    assert B.ads_author("Villaescusa-Navarro, Francisco") == "Francisco Villaescusa-Navarro"
    assert B.ads_author("CAMELS Collaboration") == "CAMELS Collaboration"


# ----------------------------------------------------------------------------- overrides
def test_overrides_by_id_and_by_title(B, proj):
    recs = [record("2101.00001", "First paper"), record("title:thesisone", "Thesis one", link="PhD thesis")]
    keep, topic_of, kept = B.apply_overrides(recs, {
        "_help": ["ignored"],
        "2101.00001": {"title": "First paper (corrected)", "date": "2023-05", "topic": proj.topic_names[3]},
        "Thesis one": {"authors": ["Ana Lopez", "Bo Li"], "comment": "from the PDF"},
    }, proj.topic_names)
    assert [r["title"] for r in keep] == ["First paper (corrected)", "Thesis one"]
    assert keep[0]["date"] == "2023-05" and keep[0]["dq"] is False
    assert topic_of == {0: 3} and kept == {}
    assert keep[1]["authors"] == ["Ana Lopez", "Bo Li"]


def test_overrides_hide_and_bad_values(B, proj, capsys):
    recs = [record("2101.00001", "First"), record("2101.00002", "Second")]
    keep, topic_of, _ = B.apply_overrides(recs, {
        "2101.00002": {"hide": True},
        "2101.00001": {"date": "May 2023", "topic": "No such topic", "colour": "red"},
        "9999.99999": {"title": "matches nothing"},
    }, proj.topic_names)
    assert [r["uid"] for r in keep] == ["2101.00001"] and topic_of == {}
    assert keep[0]["date"] == "2024-01-02"   # bad date ignored
    log = capsys.readouterr().out
    for warning in ("must look like 2025", "unknown topic", "unknown field(s) ['colour']", "no paper matches '9999.99999'"):
        assert warning in log


def test_override_abstract_is_published_in_full(B, proj):
    keep, _, _ = B.apply_overrides([record("bib1", "Journal paper", excerpt=True)], {"bib1": {"abstract": "Mine."}}, proj.topic_names)
    assert keep[0]["abstract"] == "Mine." and keep[0]["excerpt"] is False


def test_id_override_keeps_the_old_id(B, proj):
    recs = [record("title:precisioncosmologyusingcosmicvoids", "Precision cosmology using cosmic voids")]
    keep, _, kept = B.apply_overrides(recs, {
        "title:precisioncosmologyusingcosmicvoids": {"id": "title:precisioncosmologyusingvoids"},
        "title:precisioncosmologyusingvoids": {"date": "2024"},   # other fields can use the kept ID
    }, proj.topic_names)
    assert keep[0]["uid"] == "title:precisioncosmologyusingvoids" and keep[0]["date"] == "2024"
    assert kept == {"title:precisioncosmologyusingcosmicvoids": "title:precisioncosmologyusingvoids"}


def test_id_override_cannot_take_another_papers_id(B, proj, capsys):
    recs = [record("2101.00001", "First"), record("2101.00002", "Second")]
    keep, _, kept = B.apply_overrides(recs, {"2101.00002": {"id": "2101.00001"}}, proj.topic_names)
    assert [r["uid"] for r in keep] == ["2101.00001", "2101.00002"] and kept == {}
    assert "already the ID of another paper" in capsys.readouterr().out


# ----------------------------------------------------------------------------- publications-page problems
def entry(n, title, arxiv=None, authors=("Ana Lopez",), bibcode=None):
    return {"n": n, "title": title, "authors": list(authors), "label": "", "url": "", "arxiv": arxiv, "bibcode": bibcode}


def test_entry_problems(B):
    arx = {"2101.00001": {"title": "Neutrino mass from voids", "authors": ["Ana Lopez", "Bo Li"]},
           "2101.00002": {"title": "A different title on arXiv", "authors": ["Ana Lopez"]},
           "2101.00003": {"title": "Galaxy rotation curves", "authors": ["Zed Zulu"]}}
    entries = [entry(1, "Neutrino mass from voids", "2101.00001"),
               entry(2, "Old title on the publications page", "2101.00002"),   # retitled on arXiv, same authors: fine
               entry(3, "Weak lensing peaks", "2101.00003"),                  # different title AND authors
               entry(4, "Missing record", "2101.09999"),
               entry(5, "Neutrino mass from voids", "2101.00001")]            # duplicate
    out = "\n".join(B.entry_problems(entries, arx))
    assert "entry 2" not in out and "entry 1 " not in out
    assert "entry 3" in out and "wrong link?" in out
    assert "entry 4" in out and "no record for 2101.09999" in out
    assert "entry 5" in out and "duplicate of entry 1" in out


@pytest.mark.parametrize("url, expect, problem", [
    ("https://arxiv.org/abs/2101.00001", "https://arxiv.org/abs/2101.00001", False),
    ("HTTP://example.org/x", "HTTP://example.org/x", False),
    ("", "", False),
    ("_static/thesis.pdf", "https://camels.readthedocs.io/en/latest/_static/thesis.pdf", False),
    ("javascript:alert(1)", "", True),
    ("data:text/html,hi", "", True),
    ("mailto:someone@example.org", "", True),
])
def test_safe_url(B, proj, url, expect, problem):
    out, bad = B.safe_url(url, proj.pubs_url)
    assert out == expect and bool(bad) == problem


# ----------------------------------------------------------------------------- safety checks
def test_sanity_check_counts_embeddings_over_arxiv_papers(B):
    emb = {"embedding": {"vector": [1.0]}}
    entries = [entry(i, f"Paper {i}", f"2101.{i:05d}") for i in range(20)] + [entry(20 + i, f"Thesis {i}") for i in range(10)]
    arx = {e["arxiv"]: {} for e in entries if e["arxiv"]}
    s2 = [emb] * 20 + [None] * 10          # no thesis has an embedding: 67% of all entries, 100% of arXiv papers
    assert B.sanity_check(entries, arx, s2, 30) == []
    s2_down = [None] * 30                  # Semantic Scholar failed
    assert any("embeddings for only 0 of 20 arXiv papers" in p for p in B.sanity_check(entries, arx, s2_down, 30))
    assert any("more than 10% fewer" in p for p in B.sanity_check(entries[:20], arx, s2[:20], 30))
    assert any("no entries" in p for p in B.sanity_check([], {}, [], 30))


def page_data(n_links, ads_links, nads):
    papers = [{"r": [0] * n_links}]
    return {"papers": papers, "refsrc": {"both": ads_links, "s2": n_links - ads_links, "ads": 0}, "nads": nads}


def test_compare_with_previous(B):
    prev = page_data(1884, 1798, 276)
    assert B.compare_with_previous(page_data(1900, 1800, 280), prev) == []
    assert B.compare_with_previous(page_data(1700, 1650, 270), prev) == []       # 9.8% fewer links: still fine
    problems = B.compare_with_previous(page_data(1041, 0, 0), prev)             # ADS outage (measured on Quijote)
    assert len(problems) == 3 and "1041 now vs 1884" in problems[0]
    assert B.compare_with_previous(page_data(5, 0, 0), None) == []              # first build: nothing to compare
    assert B.compare_with_previous(page_data(5, 0, 0), page_data(10, 10, 10)) == []   # tiny projects are not judged


class FakeResponse:
    def __init__(self, code):
        self.status_code, self.text = code, "message"

    def json(self):
        return {"response": {"docs": ["doc"]}}


@pytest.mark.parametrize("sequence, result, calls", [
    ([503, requests.Timeout("t"), 200], ["doc"], 3),        # transient problems are retried
    ([429, 429, 429, 429], "ADS HTTP 429", 4),              # gives up after 4 attempts
    ([401, 200], "ADS HTTP 401", 1),                        # a bad token fails at once
    ([requests.ConnectionError("c")] * 4, "ADS request failed", 4),
])
def test_ads_query_retries(B, monkeypatch, sequence, result, calls):
    seq, made = list(sequence), []

    def get(*a, **k):
        x = seq.pop(0)
        made.append(x)
        if isinstance(x, Exception):
            raise x
        return FakeResponse(x)
    monkeypatch.setattr(B.requests, "get", get)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    monkeypatch.setattr(B, "ads_token", lambda: "token")
    if isinstance(result, list):
        assert B.ads_query("q", "f") == result
    else:
        with pytest.raises(RuntimeError, match=result):
            B.ads_query("q", "f")
    assert len(made) == calls


# ----------------------------------------------------------------------------- project configs
def test_both_project_configs_load(B):
    from conftest import project_config
    for name in ("camels", "quijote"):
        cfg = project_config(name)
        p = B.Project(cfg)
        assert p.name == cfg["name"] and len(p.topic_names) == len(cfg["topics"]) + 1 == p.unassigned + 1
        assert all(0 <= k < len(cfg["topics"]) for k in p.topic_seed.values())
        assert len(p.topic_short) == len(p.topic_names)


@pytest.mark.parametrize("change, message", [
    (lambda c: c["topics"].append({"name": "Topic 11", "probes": []}), "11 topics"),
    (lambda c: c.update(name="CAMELS<script>"), "may use only letters"),
    (lambda c: c.update(homepage="javascript:alert(1)"), "homepage must be an http"),
    (lambda c: c.update(pubs_url="ftp://example.org"), "pubs_url must be an http"),
])
def test_project_refuses_bad_configs(B, cfg, change, message):
    change(cfg)
    with pytest.raises(SystemExit, match=message):
        B.Project(cfg)


# ----------------------------------------------------------------------------- Semantic Scholar title matches
class S2Response:
    def __init__(self, code, data=None):
        self.status_code, self._data = code, data

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def test_s2_title_matches_are_kept_between_runs(B, monkeypatch):
    from datetime import date, timedelta
    today = date.today()
    old = (today - timedelta(days=60)).isoformat()            # older than any recheck_days (30-59)
    entries = [entry(1, "Paper on arXiv", "2101.00001"),
               entry(2, "Thesis found before"), entry(3, "Thesis missed recently"),
               entry(4, "Thesis missed long ago"), entry(5, "Brand new thesis"), entry(6, "Thesis while rate limited")]
    nt = B.norm_title
    matches = {nt("Thesis found before"): {"id": "S2-found", "checked": old},
               nt("Thesis missed recently"): {"id": None, "checked": today.isoformat()},
               nt("Thesis missed long ago"): {"id": None, "checked": old}}
    searched = []

    def s2_get(url, method="GET", **kw):
        if url.endswith("/search/match"):
            q = kw["params"]["query"]
            searched.append(q)
            if q == "Thesis while rate limited":
                return S2Response(429)
            if q == "Thesis missed long ago":
                return S2Response(200, {"data": [{"paperId": "S2-late", "title": q}]})   # now known to Semantic Scholar
            return S2Response(404, {"error": "no match"})
        return S2Response(200, [{"paperId": k} for k in kw["json"]["ids"]])              # the batch request
    monkeypatch.setattr(B, "s2_get", s2_get)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    recs = B.fetch_semantic_scholar(entries, {}, matches)
    # only the stale miss, the new title and the rate-limited one are searched
    assert searched == ["Thesis missed long ago", "Brand new thesis", "Thesis while rate limited"]
    assert [r["paperId"] if r else None for r in recs] == ["ARXIV:2101.00001", "S2-found", None, "S2-late", None, None]
    assert matches[nt("Thesis missed long ago")] == {"id": "S2-late", "checked": today.isoformat()}
    assert matches[nt("Brand new thesis")] == {"id": None, "checked": today.isoformat()}
    assert nt("Thesis while rate limited") not in matches          # a failed search is tried again next time
    assert matches[nt("Thesis found before")]["checked"] == old    # known IDs are not searched again


def test_recheck_days_spread(B):
    days = {B.recheck_days(f"title{i}") for i in range(200)}
    assert min(days) >= 30 and max(days) <= 59 and len(days) > 20


def test_favicon(B):
    import urllib.parse
    for name, letter in (("CAMELS", "C"), ("Quijote", "Q"), ("x<y", "X")):
        uri = B.favicon(name)
        svg = urllib.parse.unquote(uri.split(",", 1)[1])
        assert uri.startswith("data:image/svg+xml,") and f">{letter}</text>" in svg and "<y" not in svg


# ----------------------------------------------------------------------------- arXiv-search projects
def feed(total, ids_authors):
    entries = "".join(f"<entry><id>http://arxiv.org/abs/{i}v2</id><title>Paper {i}</title>"
                      + "".join(f"<author><name>{a}</name></author>" for a in au) + "</entry>" for i, au in ids_authors)
    return ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
            f"<opensearch:totalResults>{total}</opensearch:totalResults>{entries}</feed>")


def test_arxiv_search_source_pages_and_checks_the_author(B, monkeypatch):
    pages = {0: feed(3, [("2601.00001", ["Ann Doe-Smith", "B. Roe"]), ("2601.00002", ["Ann Doe", "Smith Jones"])]),
             2: feed(3, [("2512.00003", ["A. Doe-Smith"])])}
    monkeypatch.setattr(B, "arxiv_get", lambda params: pages[params["start"]])
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    got = B.fetch_entries_arxiv('au:"Doe-Smith"', "Doe-Smith", page=2)
    # 2601.00002 matched the words "Doe" and "Smith" in two different names: skipped
    assert [e["arxiv"] for e in got] == ["2601.00001", "2512.00003"] and [e["n"] for e in got] == [1, 2]
    assert got[0]["url"] == "https://arxiv.org/abs/2601.00001" and got[0]["bibcode"] is None


class ArxivResponse:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")


def test_arxiv_get_retries_a_403_block_and_identifies_itself(B, monkeypatch):
    # Dec 2026: arXiv answered every request from the update job with 403; it must be retried, not fatal
    answers, calls = [ArxivResponse(403), ArxivResponse(429), ArxivResponse(200, "<feed/>")], []
    def get(url, headers, timeout, params):
        calls.append((url, headers))
        return answers.pop(0)
    monkeypatch.setattr(B.requests, "get", get)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    assert B.arxiv_get({"id_list": "2601.00001"}) == "<feed/>" and len(calls) == 3
    url, headers = calls[0]
    assert url.startswith("https://export.arxiv.org/") and B.REPO_URL in headers["User-Agent"]


def test_arxiv_get_gives_up_after_six_attempts(B, monkeypatch):
    calls = []
    monkeypatch.setattr(B.requests, "get", lambda *a, **k: calls.append(1) or ArxivResponse(503))
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    with pytest.raises(requests.HTTPError):
        B.arxiv_get({"id_list": "2601.00001"})
    assert len(calls) == 6


def test_arxiv_get_reports_a_persistent_403_as_a_block(B, monkeypatch):
    calls = []
    monkeypatch.setattr(B.requests, "get", lambda *a, **k: calls.append(1) or ArxivResponse(403))
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    with pytest.raises(B.ArxivBlocked):
        B.arxiv_get({"id_list": "2601.00001"})
    assert len(calls) == B.ARXIV_403_ATTEMPTS


def blocked(*a, **k):
    raise B_module().ArxivBlocked("arXiv HTTP 403 Forbidden 3 times")


def B_module():
    import build_atlas
    return build_atlas


ADS_DOCS = [  # a preprint (arXiv bibcode) and a published paper (journal bibcode) as ADS returns them
    {"bibcode": "2026arXiv261117299D", "identifier": ["2026arXiv261117299D", "arXiv:2611.17299", "10.48550/arXiv.2611.17299"],
     "title": ["A  preprint"], "abstract": "Preprint abstract.", "author": ["Doe, Ann", "Roe, B."], "entry_date": "2026-11-27T00:00:00Z"},
    {"bibcode": "2026ApJ...901...12D", "identifier": ["arXiv:2601.00001", "2026arXiv260100001D", "10.3847/xyz"],
     "title": ["A published paper"], "abstract": "Journal abstract.", "author": ["Doe, Ann"], "entry_date": "2026-05-03T00:00:00Z"},
]


def test_fetch_arxiv_falls_back_to_ads_when_arxiv_blocks(B, monkeypatch):
    # Dec 2026: arXiv answers GitHub's runners with 403 whatever the client sends
    monkeypatch.setattr(B, "fetch_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: "tok")
    monkeypatch.setattr(B, "ads_query", lambda q, fl, **k: ADS_DOCS)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    got = B.fetch_arxiv(["2611.17299", "2601.00001"])
    assert got["2611.17299"] == {"title": "A preprint", "abstract": "Preprint abstract.", "published": "2026-11-27",
                                 "authors": ["Ann Doe", "B. Roe"], "source": "ads", "journal_abstract": False}
    # ADS listed the published paper months after its arXiv month: the date falls back to the month
    assert got["2601.00001"]["published"] == "2026-01" and got["2601.00001"]["journal_abstract"] is True


def test_fetch_arxiv_without_ads_token_still_fails_when_blocked(B, monkeypatch):
    monkeypatch.setattr(B, "fetch_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: None)
    with pytest.raises(B.ArxivBlocked):
        B.fetch_arxiv(["2601.00001"])


def test_journal_abstracts_from_the_ads_fallback_are_excerpted(B, monkeypatch):
    monkeypatch.setattr(B, "fetch_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: "tok")
    monkeypatch.setattr(B, "ads_query", lambda q, fl, **k: ADS_DOCS)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    arx = B.fetch_arxiv(["2611.17299", "2601.00001"])
    entries = [{"arxiv": a, "bibcode": None, "title": "x", "authors": [], "label": "arXiv",
                "url": f"https://arxiv.org/abs/{a}"} for a in ("2611.17299", "2601.00001")]
    recs = B.make_records(entries, arx, [None, None], {}, {})
    assert [r["excerpt"] for r in recs] == [False, True]


def test_ads_fallback_keeps_the_abstracts_the_page_already_shows(B, monkeypatch):
    # without this, 80% of the fvillaescusa abstracts became excerpts (ADS has the journal abstract)
    monkeypatch.setattr(B, "fetch_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: "tok")
    monkeypatch.setattr(B, "ads_query", lambda q, fl, **k: ADS_DOCS)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    previous = {"2601.00001": {"id": "2601.00001", "t": "arXiv title", "ab": "Full arXiv abstract.", "abx": 0,
                               "d": "2026-01-05", "dq": 0, "names": ["Ann Doe", "Cy Poe"]}}
    got = B.fetch_arxiv(["2611.17299", "2601.00001"], previous)
    assert got["2601.00001"]["abstract"] == "Full arXiv abstract." and got["2601.00001"]["title"] == "arXiv title"
    assert got["2601.00001"]["published"] == "2026-01-05" and got["2601.00001"]["journal_abstract"] is False
    assert got["2601.00001"]["authors"] == ["Ann Doe", "Cy Poe"]
    assert got["2611.17299"]["abstract"] == "Preprint abstract."      # new paper: from ADS
    # an excerpt on the current page is not reused as if it were a full abstract
    previous["2601.00001"]["abx"] = 1
    assert B.fetch_arxiv(["2601.00001"], previous)["2601.00001"]["journal_abstract"] is True


def test_fetch_entries_falls_back_to_an_ads_search(B, monkeypatch):
    queries = []
    def ads_query(q, fl, rows=200, start=0, sort=None, **k):
        queries.append((q, start, sort))
        docs = ADS_DOCS[::-1] + [{"bibcode": "2025PhRvD..1..1X", "identifier": ["arXiv:2512.00003"], "title": ["Other"],
                            "author": ["Doecker, Z."]},          # matches the words, not the surname: skipped
                           {"bibcode": "2025Thesis", "identifier": ["10.1/abc"], "title": ["No arXiv"],
                            "author": ["Doe, Ann"]}]             # no arXiv ID: skipped
        return docs[start:start + rows]
    monkeypatch.setattr(B, "fetch_entries_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: "tok")
    monkeypatch.setattr(B, "ads_query", ads_query)
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    got = B.fetch_entries_arxiv('au:"Doe"', "Doe", page=2)
    assert [e["arxiv"] for e in got] == ["2611.17299", "2601.00001"] and [e["n"] for e in got] == [1, 2]
    assert got[0]["authors"] == ["Ann Doe", "B. Roe"] and got[0]["url"] == "https://arxiv.org/abs/2611.17299"
    assert queries[0] == ('author:"Doe"', 0, "date desc") and [s for _, s, _ in queries] == [0, 2, 4]


def test_ads_search_keeps_papers_of_the_current_page_it_misses(B, monkeypatch):
    # ADS lists some papers under 'Navarro, Francisco Villaescusa-', so its author search misses them
    monkeypatch.setattr(B, "fetch_entries_arxiv_api", blocked)
    monkeypatch.setattr(B, "ads_token", lambda: "tok")
    monkeypatch.setattr(B, "ads_query", lambda q, fl, rows=200, start=0, **k: ADS_DOCS[start:start + rows])
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    prev = {"authors": ["Ann Doe", "Cy Poe"],
            "papers": [{"id": "2606.30855", "t": "Missed by ADS", "au": [1, 0]}, {"id": "2611.17299", "t": "x", "au": [0]},
                       {"id": "2020ApJ...1..1X", "t": "Not an arXiv ID", "au": [0]}]}
    got = B.fetch_entries_arxiv('au:"Doe"', "Doe", previous=B.previous_papers(prev))
    assert [e["arxiv"] for e in got] == ["2611.17299", "2606.30855", "2601.00001"] and [e["n"] for e in got] == [1, 2, 3]
    assert got[1]["title"] == "Missed by ADS" and got[1]["authors"] == ["Cy Poe", "Ann Doe"]


@pytest.mark.parametrize("aid, month", [("2611.17299", "2026-11"), ("0704.0001", "2007-04"),
                                        ("astro-ph/0601001", "2006-01"), ("math.GT/9912001", "1999-12")])
def test_arxiv_id_month(B, aid, month):
    assert B.arxiv_id_month(aid) == month


def test_fetch_arxiv_uses_the_retrying_request(B, monkeypatch):
    monkeypatch.setattr(B, "arxiv_get", lambda params: '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                        '<id>http://arxiv.org/abs/2601.00001v1</id><title>A  paper</title><summary>Abs</summary>'
                        '<published>2026-01-02T00:00:00Z</published><author><name>Ann Doe</name></author></entry></feed>')
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    assert B.fetch_arxiv(["2601.00001"]) == {"2601.00001": {"title": "A paper", "abstract": "Abs",
                                                            "published": "2026-01-02", "authors": ["Ann Doe"]}}


def test_arxiv_search_source_refuses_a_short_answer(B, monkeypatch):
    monkeypatch.setattr(B, "arxiv_get", lambda params: feed(5, [("2601.00001", ["Ann Doe"])]) if params["start"] == 0 else feed(5, []))
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit, match="returned 1 of 5"):
        B.fetch_entries_arxiv('au:"Doe"', "Doe")


def test_project_source_and_text_settings(B, cfg):
    p = B.Project(cfg)
    assert (p.source, p.title, p.subject, p.page_extra) == (None, f"{cfg['name']} Literature Atlas", f"{cfg['name']} simulations", {})
    cfg.update(source={"type": "arxiv", "query": 'au:"Doe"', "author": "Doe"}, title="Ann Doe: Publications",
               axis_labels={"suite": ["Simulations", "simulations"]})
    p = B.Project(cfg)
    assert p.source["author"] == "Doe" and p.title == "Ann Doe: Publications" and "axis_labels" in p.page_extra
    cfg.update(source={"type": "ads"})
    with pytest.raises(SystemExit, match="source must be"):
        B.Project(cfg)


def test_hyphenated_surnames_are_not_merged_by_their_last_part(B):
    c = B.canonical_authors(["P. Gómez-Alvarez", "Pedro Tarancón-Álvarez", "A. Manjón-García", "Alex M. Garcia",
                             "F. Villaescusa Navarro", "Francisco Villaescusa-Navarro", "D. Anglés-Alcázar", "Daniel Angles-Alcazar"])
    assert c["P. Gómez-Alvarez"] == "P. Gómez-Alvarez" and c["A. Manjón-García"] == "A. Manjón-García"
    assert c["F. Villaescusa Navarro"] == "Francisco Villaescusa-Navarro"   # the same surname written with a space
    assert c["D. Anglés-Alcázar"] == c["Daniel Angles-Alcazar"]


def test_author_aliases_merge_misspellings(B):
    recs = [{"authors": ["Francesco Doe-Roe", "B. Lee"]}, {"authors": ["Francisco Doe-Roe"]}]
    authors, au_of = B.author_index(recs, {"Francesco Doe-Roe": "Francisco Doe-Roe"})
    assert authors == ["B. Lee", "Francisco Doe-Roe"] and au_of == [[1, 0], [1]]


def test_large_collaborations_count_only_their_first_authors(B):
    au_of = [[0, 1], [1, 2], [0, 1, 2, 3, 4, 5]]   # the last paper is a "large collaboration" with co_max=3
    shown, pairs, npap = B.coauthor_network(au_of, co_max=3)
    assert shown == [0, 1, 2] and pairs == {(0, 1): 2, (1, 2): 2, (0, 2): 1} and npap == {0: 2, 1: 3, 2: 2}
    shown, pairs, npap = B.coauthor_network(au_of, co_max=3, keep=5)   # the owner (5) always counts
    assert shown == [0, 1, 2, 5] and pairs[(0, 3)] == 1 and len(pairs) == 6
    assert B.coauthor_network(au_of)[0] == [0, 1, 2, 3, 4, 5] and len(B.coauthor_network(au_of)[1]) == 15
