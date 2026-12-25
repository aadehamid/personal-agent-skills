"""Regression tests. Most cases are bugs that were actually hit while validating
the knowledge-management corpus by hand; the test names say which."""
from __future__ import annotations

import json
import os
import random
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest
from markdown_it import MarkdownIt
from typer.testing import CliRunner

from kb import checks, citers, config, coverage, dupes, quotes
from kb import vault as V
from kb.cli import app


# ---------------------------------------------------------------- fixtures

def write(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def raw(vault: Path, name: str, url: str, body: str = "body text", refs: list[str] | None = None,
        quote_url: bool = True) -> Path:
    u = f'"{url}"' if quote_url else url
    r = "wiki_refs: []\n" if not refs else "wiki_refs:\n" + "".join(f"  - {x}\n" for x in refs)
    return write(vault / "Raw" / name,
                 f"---\nurl: {u}\ntitle: T\ntype: Source\nfetch_status: ingested\n{r}---\n\n{body}\n")


def page(vault: Path, rel: str, body: str, sources: list[str] | None = None) -> Path:
    src = "".join(f"  - id: s{i}\n    resource: {s}\n    title: t\n" for i, s in enumerate(sources or []))
    fm = f"---\ntype: summary\ntitle: X\nsources:\n{src}updated: 2026-01-01\n---\n" if sources is not None \
        else "---\ntype: summary\ntitle: X\nupdated: 2026-01-01\n---\n"
    return write(vault / rel, fm + "\n" + body + "\n")


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path / "Vault"
    (v / "Raw").mkdir(parents=True)
    write(v / "Wiki" / "index.md", "# Index\n")
    write(v / "Wiki" / "log.md", "# Log\n\n## 2026-01-02\n* x\n\n## 2026-01-01\n* y\n")
    return v


def bundle(v: Path, **kw) -> config.Bundle:
    return config.Bundle(name="Test", path=v, **kw)


# ---------------------------------------------------------- exact citation

def test_cite_regex_does_not_match_hashed_duplicate_prefix():
    # `foo.md` counted as cited because `foo-0041df.md` contains it.
    rx = V.cite_regex("doc-lucas-beyer-intro.md")
    assert not rx.search("see doc-lucas-beyer-intro-0041df.md")
    assert not rx.search("see x-doc-lucas-beyer-intro.md")
    assert rx.search("resource: ../../Raw/doc-lucas-beyer-intro.md")
    assert rx.search("`[source: doc-lucas-beyer-intro.md]`")


def test_cite_regex_matches_url_encoded_name():
    assert V.cite_regex("a b.md").search("[x](../Raw/a%20b.md)")


def test_coverage_ignores_log_mentions_and_prefix_matches(vault):
    raw(vault, "foo.md", "https://a")
    raw(vault, "foo-0041df.md", "https://b")
    page(vault, "Wiki/summaries/s.md", "cites [it](../../Raw/foo-0041df.md) only")
    write(vault / "Wiki" / "log.md", "# Log\n\n## 2026-01-01\n* removed foo.md\n")
    r = coverage.run(bundle(vault))
    assert [u["file"] for u in r.data["uncited"]] == ["foo.md"]
    assert r.exit_code == 1


def test_coverage_uncited_ok_and_stale_entries(vault):
    raw(vault, "dup.md", "https://a")
    r = coverage.run(bundle(vault, uncited_ok={"dup.md": "duplicate", "gone.md": "x"}))
    assert r.exit_code == 0
    assert r.data["uncited_ok"][0]["reason"] == "duplicate"
    assert any("gone.md" in w for w in r.warnings)


# ------------------------------------------------------------------ dupes

def test_dupes_quoted_and_unquoted_urls_are_the_same_source(vault):
    # The sync's URL guard missed `url: "..."` vs `url: ...`; kb must not.
    raw(vault, "a.md", "https://x.com/post/", quote_url=True)
    raw(vault, "a-bf4dbf.md", "http://x.com/post", quote_url=False)
    raw(vault, "other.md", "https://x.com/different")
    (r,) = dupes.run([bundle(vault)])
    assert r.exit_code == 1
    assert list(r.data["exact"].values()) == [["a-bf4dbf.md", "a.md"]]


def test_dupes_cross_bundle_is_information_only(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    raw(a, "x.md", "https://same")
    raw(b, "y.md", "https://same")
    reps = dupes.run([config.Bundle("A", a), config.Bundle("B", b)], cross=True)
    assert all(r.exit_code == 0 for r in reps)
    assert reps[-1].data["cross"]


# ----------------------------------------------------------------- quotes

SRC = ("There’s no single best model, as every problem has different needs. "
       "Older OCR was brittle. It was used to train [72 models on the Hub](https://hf.co/x). "
       "HTML is one of the most popular output formats. **The main challenge** lies here.")


def qpage(vault: Path, body: str) -> Path:
    write(vault / "Raw" / "src.md", f"---\nurl: u\n---\n{SRC}\n")
    return page(vault, "Wiki/summaries/p.md", body, sources=["../../Raw/src.md"])


def assert_quote_results(p, *expected):
    """Pin the extracted text and verdict together, not just the total count."""
    r = quotes.run(p, None, [])
    assert [(row["quote"], row["verdict"]) for row in r.data["quotes"]] == list(expected)
    reasons = {"drift": "DRIFT", "missing": "MISSING from permitted sources", "short": "too short to verify"}
    errors = [(text, reasons[verdict]) for text, verdict in expected if verdict != "verified"]
    assert r.exit_code == int(bool(errors))
    assert len(r.failures) == len(errors)
    for failure, (text, reason) in zip(r.failures, errors):
        assert text in failure and reason in failure
    for verdict in ("verified", "missing", "drift", "short", "ignored"):
        assert r.data["counts"][verdict] == sum(v == verdict for _, v in expected)


def assert_missing_quotes(p, *expected):
    assert_quote_results(p, *((text, "missing") for text in expected))


def test_quotes_curly_apostrophe_drift(vault):
    p = qpage(vault, 'They say "There\'s no single best model".')
    assert_quote_results(p, ("There's no single best model", "drift"))


def test_quotes_exact_curly_passes(vault):
    p = qpage(vault, "They say “There’s no single best model, as every problem has different needs.”")
    assert_quote_results(p, ("There’s no single best model, as every problem has different needs.", "verified"))


def test_quotes_changed_terminal_punctuation_is_drift_not_verified(vault):
    # Codex review: the source continues "model, as ..."; a period is a change.
    p = qpage(vault, "They say “There’s no single best model.”")
    assert_quote_results(p, ("There’s no single best model.", "drift"))


def test_quotes_case_drift(vault):
    p = qpage(vault, 'HTML is "One of the most popular" formats.')
    assert_quote_results(p, ("One of the most popular", "drift"))


def test_quotes_link_and_bold_markup_stripped_both_sides(vault):
    p = qpage(vault, 'Used to train "72 models on the Hub". And "The main challenge lies here".')
    assert_quote_results(p, ("72 models on the Hub", "verified"), ("The main challenge lies here", "verified"))


def test_quotes_short_quote_does_not_shift_pairing(vault):
    # A minimum-length filter skipped "brittle" and paired its closing mark
    # with the next opening one, producing 16 false misses.
    p = qpage(vault, 'It was "brittle", and an invented "open models always win".')
    assert_quote_results(p, ("brittle", "verified"), ("open models always win", "missing"))


def test_quotes_unbalanced_paragraph_fails_closed(vault):
    p = qpage(vault, 'He said "invented and then "other".')
    r = quotes.run(p, None, [])
    assert r.exit_code == 1 and any("do not pair" in f for f in r.failures)


def test_quotes_unclosed_curly_fails_closed(vault):
    p = qpage(vault, "Claim: “invented guarantee")
    r = quotes.run(p, None, [])
    assert r.exit_code == 1 and any("curly quote marks in this paragraph are unpaired" in f for f in r.failures)


def test_quotes_blockquote_checked_status_callout_skipped(vault):
    p = qpage(vault, "> Partial. One source so far.\n\ntext\n\n> Older OCR was brittle.")
    assert_quote_results(p, ("Older OCR was brittle.", "verified"))


def test_quotes_ellipsis_fragments_checked_separately(vault):
    p = qpage(vault, '"There’s no single best model ... every problem has different needs"')
    assert_quote_results(p, ("There’s no single best model ... every problem has different needs", "verified"))


def test_quotes_code_spans_ignored(vault):
    p = qpage(vault, 'Run `kb --name "not a quote"` now.')
    assert_quote_results(p)


def test_quotes_no_sources_is_a_failure(vault):
    p = page(vault, "Wiki/summaries/n.md", "No quotations here.")
    r = quotes.run(p, None, [])
    assert r.exit_code == 1 and any("no permitted sources" in f for f in r.failures)


# -------------------------------------------------------- wiki_refs / check

def test_wiki_refs_parses_names_with_spaces_and_quotes():
    fm = 'url: x\nwiki_refs:\n  - Wiki/concepts/Reward Model.md\n  - "Wiki/summaries/a.md"\n'
    assert V.wiki_refs(fm) == ["Wiki/concepts/Reward Model.md", "Wiki/summaries/a.md"]


def test_check_wiki_refs_malformed_ref_is_warning_not_failure(vault):
    page(vault, "Wiki/summaries/s.md", "cites [r](../../Raw/r.md)")
    raw(vault, "r.md", "https://a", refs=["Wiki/summaries/s"])
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert not r.failures and any("missing `.md`" in w for w in r.warnings)


def test_check_wiki_refs_non_citing_wiki_page_fails(vault):
    page(vault, "Wiki/summaries/s.md", "cites something else")
    raw(vault, "r.md", "https://a", refs=["Wiki/summaries/s.md"])
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert any("not reciprocated" in f for f in r.failures)


@pytest.mark.parametrize("stamp", [
    "generated:\n  by: agent\n  at: '2026-01-01T00:00:00Z'",
    "generated:\n  at: 2026-01-01T00:00:00Z",
    'generated: {at: "2026-01-01T00:00:00Z"}',
])
def test_stamp_formats(vault, stamp):
    write(vault / "Wiki/s.md", f"---\nupdated: 2026-01-01\n{stamp}\n---\n")
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), "2026-01-01")
    assert not r.failures


@pytest.mark.parametrize("stamp,since", [
    ("generated: {at: bad}", None),
    ("generated: {at: 2026-02-31T00:00:00Z}", None),
    ("generated: {at: '2026-01-01T00:00:00Zjunk'}", None),
    ("generated: {by: agent}", None),
    ("generated: null", None),
    ("# generated: {at: 2026-01-01T00:00:00Z}", "2026-01-01"),
    ("other:\n  generated: {at: 2026-01-01T00:00:00Z}", "2026-01-01"),
])
def test_bad_or_incidental_stamp(vault, stamp, since):
    write(vault / "Wiki/s.md", f"---\nupdated: 2026-01-01\n{stamp}\n---\n")
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), since)
    expected = "missing `generated`" if since else (
        "not valid YAML" if "02-31" in stamp else "unparseable generated timestamp")
    assert len(r.failures) == 1 and expected in r.failures[0]


@pytest.mark.parametrize("value", [
    "2026-1-1T1:2:3Z", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00.5Z",
    "2026-01-01 00:00:00Z", "2026-01-01T00:00:00+01:00", "2026-01-01T00:00:00",
    "2999-01-01T00:00:00Z", "2026-01- 1T00:00:00Z",
])
@pytest.mark.parametrize("quote", ["", "'"])
def test_utc_format_independent_of_quoting(vault, value, quote):
    write(vault / "Wiki/s.md", f"---\ngenerated:\n  at: {quote}{value}{quote}\n---\n")
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), None)
    expected = "in the future" if value.startswith("2999") else "unparseable generated timestamp"
    assert len(r.failures) == 1 and expected in r.failures[0]


@pytest.mark.parametrize("value", ["!!bool bad", "!!timestamp bad", "!!int ''", "!!float ''"])
@pytest.mark.parametrize("timestamp_text", [True, False])
def test_invalid_scalar_tags_raise_vault_error(value, timestamp_text):
    with pytest.raises(V.VaultError, match="not valid YAML"):
        V.fm_data(f"generated:\n  at: {value}", timestamp_text=timestamp_text)


@pytest.mark.parametrize("updated,since", [
    ("2026-2-01T00:00:00Z", "2026-10-01"),
    ("2026-01-5T00:00:00Z", "2026-01-10"),
    ("2026-10-1T00:00:00Z", "2026-10-10"),
])
def test_stamp_cutoff_uses_normalized_dates(vault, updated, since):
    write(vault / "Wiki/s.md", f"---\nupdated: {updated}\n---\n")
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), since)
    assert not r.failures


@pytest.mark.parametrize("updated,expected", [
    ("2026-2-01", ""), ("'2026-2-01T00:00:00Z'", ""),
    ("2026-10-01T00:30:00+02:00", ""), ("'2026-10-01T00:30:00+02:00'", ""),
    ("2026-09-30T23:30:00-02:00", "missing `generated`"),
    ("'2026-09-30T23:30:00-02:00'", "missing `generated`"),
    ("2026-10-01", "missing `generated`"), ("'2026-10-02'", "missing `generated`"),
    ("'2026-02-31'", "invalid `updated`"), ("'10/05/2026'", "invalid `updated`"),
    ("false", "invalid `updated`"), ("0", "invalid `updated`"), ("null", "invalid `updated`"),
])
def test_stamp_cutoff_boundary(vault, updated, expected):
    write(vault / "Wiki/s.md", f"---\nupdated: {updated}\n---\n")
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), "2026-10-01")
    if expected:
        assert len(r.failures) == 1 and expected in r.failures[0]
    else:
        assert not r.failures


def test_check_stamp_in_future_fails(vault):
    write(vault / "Wiki" / "summaries" / "s.md",
          '---\ntype: summary\nupdated: 2026-01-01\ngenerated: { by: "agent:x", at: "2999-01-01T00:00:00Z" }\n---\nx\n')
    r = checks.Report("check")
    checks.check_stamps(r, bundle(vault), None)
    assert any("future" in f for f in r.failures)


def test_check_log_order(vault):
    write(vault / "Wiki" / "log.md", "# Log\n\n## 2026-01-01\n\n## 2026-01-02\n")
    r = checks.Report("check")
    checks.check_log(r, bundle(vault))
    assert any("newest-first" in f for f in r.failures)


# ------------------------------------------------------------------ citers

def test_citers_lists_lines_and_flags_unlisted(vault):
    raw(vault, "r.md", "https://a")
    page(vault, "Wiki/summaries/s.md", "line one\nsee [r](../../Raw/r.md) here")
    r = citers.run(bundle(vault), "r")
    assert r.data["citing_pages"] == ["Wiki/summaries/s.md"]
    assert r.data["lines"][0]["line"] == 8
    assert any("not in its wiki_refs" in w for w in r.warnings)


# --------------------------------------------------------------------- CLI

def _cfg(tmp_path: Path, v: Path) -> Path:
    return write(tmp_path / "knowledge-ingest.config.json",
                 json.dumps({"bundles": [{"name": "Test", "path": str(v)}]}))


def test_cli_exit_codes_and_json(tmp_path, vault):
    raw(vault, "r.md", "https://a")
    cfg = _cfg(tmp_path, vault)
    runner = CliRunner()
    res = runner.invoke(app, ["--config", str(cfg), "coverage", "Test", "--json"])
    assert res.exit_code == 1
    assert json.loads(res.stdout)["reports"][0]["uncited"][0]["file"] == "r.md"
    page(vault, "Wiki/summaries/s.md", "[r](../../Raw/r.md)")
    assert runner.invoke(app, ["--config", str(cfg), "coverage", "Test"]).exit_code == 0


def test_cli_unknown_bundle_is_usage_error(tmp_path, vault):
    res = CliRunner().invoke(app, ["--config", str(_cfg(tmp_path, vault)), "coverage", "Nope"])
    assert res.exit_code == 2


def test_cli_sync_sim_without_simulator_is_usage_error(tmp_path, vault):
    res = CliRunner().invoke(app, ["--config", str(_cfg(tmp_path, vault)), "sync-sim"])
    assert res.exit_code == 2


def test_config_discovery_walks_up(tmp_path, vault, monkeypatch):
    _cfg(tmp_path, vault)
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    monkeypatch.delenv("KB_CONFIG", raising=False)
    assert config.load().bundles[0].name == "Test"


# ------------------------------------------- Codex review 2026-10-04 (kb CLI)

def test_quotes_no_substring_inside_a_word(vault):
    write(vault / "Raw" / "w.md", "---\nurl: u\n---\nWe concatenate. Counting is software dependents.\n")
    p = page(vault, "Wiki/summaries/w.md", 'A "cat" and "is software dependent".', sources=["../../Raw/w.md"])
    assert_missing_quotes(p, "cat", "is software dependent")


def test_quotes_ellipsis_fragments_must_be_in_order(vault):
    write(vault / "Raw" / "o.md", "---\nurl: u\n---\nomega came first, then much later alpha.\n")
    p = page(vault, "Wiki/summaries/o.md", '"alpha ... omega"', sources=["../../Raw/o.md"])
    assert_missing_quotes(p, "alpha ... omega")


def test_quotes_never_span_two_sources(vault):
    write(vault / "Raw" / "a.md", "---\nurl: u\n---\nthe very last\n")
    write(vault / "Raw" / "b.md", "---\nurl: v\n---\nfirst of all\n")
    p = page(vault, "Wiki/summaries/ab.md", '"last first of"', sources=["../../Raw/a.md", "../../Raw/b.md"])
    assert_missing_quotes(p, "last first of")


def test_quotes_literal_underscore_and_asterisk_are_kept(vault):
    assert quotes.visible("set foo_bar to x*y now") == "set foo_bar to x*y now"
    write(vault / "Raw" / "u.md", "---\nurl: u\n---\nset foo_bar to x*y now\n")
    p = page(vault, "Wiki/summaries/u.md", '"set foobar to" and "x y now"', sources=["../../Raw/u.md"])
    assert_missing_quotes(p, "set foobar to", "x y now")


def test_quotes_source_frontmatter_and_html_are_not_evidence(vault):
    write(vault / "Raw" / "h.md", '---\nurl: u\ntitle: Invented Guarantee\n---\n<img alt="Hidden promise here"> body\n')
    p = page(vault, "Wiki/summaries/h.md", '"Invented Guarantee" and "Hidden promise here"', sources=["../../Raw/h.md"])
    assert_missing_quotes(p, "Invented Guarantee", "Hidden promise here")


def test_quotes_indented_blockquote_checked_and_status_word_exact(vault):
    p = qpage(vault, "text\n\n   > invented guarantee here\n\nmore\n\n> Noteworthy invented line")
    assert_missing_quotes(p, "invented guarantee here", "Noteworthy invented line")


def test_mention_regex_rejects_backup_suffix_but_allows_sentence_period():
    rx = V.mention_regex("foo.md")
    assert not rx.search("obsolete foo.md.bak")
    assert rx.search("see foo.md.")


def test_only_citation_forms_count(vault):
    # Codex re-review: bare mentions (`cp foo.md /tmp`, "obsolete foo.md") certified coverage.
    raw(vault, "foo.md", "https://a")
    for i, bare in enumerate(["cp foo.md /tmp", "obsolete foo.md", "foo.md..bak", "see foo.md.", "per Raw/foo.md."]):
        pg = page(vault, f"Wiki/summaries/bare{i}.md", bare)
        assert "foo.md" not in V.cited_raw_files(vault, pg), bare
    for i, cite in enumerate(["[x](../../Raw/foo.md)", "[x](../../Raw/foo.md#sec)", "[x](<../../Raw/foo.md>)",
                              "`[source: foo.md]`", "[x](../../Raw/foo.md 'title')"]):
        pg = page(vault, f"Wiki/summaries/cite{i}.md", cite)
        assert "foo.md" in V.cited_raw_files(vault, pg), cite
    fm = page(vault, "Wiki/summaries/fm.md", "body", sources=["../../Raw/foo.md"])
    assert "foo.md" in V.cited_raw_files(vault, fm)


def test_raw_files_include_uppercase_extension(vault):
    write(vault / "Raw" / "UP.MD", "---\nurl: u\n---\nx\n")
    assert [p.name for p in V.raw_files(vault)] == ["UP.MD"]


def test_wiki_refs_inline_list_and_comments():
    assert V.wiki_refs("wiki_refs: [Wiki/a.md, 'Wiki/b c.md']") == ["Wiki/a.md", "Wiki/b c.md"]
    assert V.wiki_refs("wiki_refs:\n  - Wiki/a.md # primary\n") == ["Wiki/a.md"]


def test_check_inline_wiki_refs_to_missing_page_fails(vault):
    write(vault / "Raw" / "r.md", "---\nurl: u\nwiki_refs: [Wiki/missing.md]\n---\nx\n")
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert any("missing page" in f for f in r.failures)


def test_check_unlisted_citer_fails(vault):
    page(vault, "Wiki/summaries/s.md", "cites [r](../../Raw/r.md)")
    raw(vault, "r.md", "https://a")
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert any("not in its wiki_refs" in f for f in r.failures)


def test_check_learning_path_ref_needs_transitive_citation(vault):
    raw(vault, "r.md", "https://a", refs=["Learning Path/1 - Stage.md"])
    write(vault / "Learning Path" / "1 - Stage.md", "# Stage\n\nnothing relevant\n")
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert any("neither cites it" in f for f in r.failures)
    page(vault, "Wiki/summaries/s.md", "cites [r](../../Raw/r.md)")
    write(vault / "Learning Path" / "1 - Stage.md", "# Stage\n\n[s](../Wiki/summaries/s.md)\n")
    raw(vault, "r.md", "https://a", refs=["Learning Path/1 - Stage.md", "Wiki/summaries/s.md"])
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert not r.failures


def test_nested_index_page_is_not_reserved(vault):
    raw(vault, "r.md", "https://a")
    write(vault / "Wiki" / "topics" / "index.md", "---\ntype: index\n---\ncites [r](../../Raw/r.md)\n")
    assert coverage.run(bundle(vault)).exit_code == 0


def test_check_missing_validator_fails_closed(tmp_path, vault):
    cfg = config.Config(path=None, root=None, bundles=[])
    r = checks.run(bundle(vault), cfg, None)
    assert any("no schema validator" in f for f in r.failures)


def test_check_anchored_link_is_checked(vault):
    page(vault, "Wiki/summaries/s.md", "[x](missing.md#anchor)")
    r = checks.Report("check")
    checks.check_links(r, bundle(vault))
    assert any("missing.md" in f for f in r.failures)


def test_json_envelope_is_stable_and_errors_are_json(tmp_path, vault):
    cfg = _cfg(tmp_path, vault)
    runner = CliRunner()
    one = json.loads(runner.invoke(app, ["--config", str(cfg), "coverage", "Test", "--json"]).stdout)
    assert set(one) >= {"status", "reports"} and isinstance(one["reports"], list)
    res = runner.invoke(app, ["--config", str(tmp_path / "missing.json"), "coverage", "--json"])
    assert res.exit_code == 2 and json.loads(res.stdout)["status"] == "error"


def test_malformed_config_is_exit_2(tmp_path, vault):
    bad = write(tmp_path / "bad.json", "{not json")
    res = CliRunner().invoke(app, ["--config", str(bad), "coverage", "--json"])
    assert res.exit_code == 2 and json.loads(res.stdout)["status"] == "error"


def _fake_sim(tmp_path, vault, output: dict) -> Path:
    """A simulator that prints `output` from a file, so shell quoting can never be the
    reason a test passes (an earlier version broke its own quoting and exited 2)."""
    out = write(tmp_path / "sim.json", json.dumps(output))
    sim = write(tmp_path / "sim.py", f"import sys\nsys.stdout.write(open({str(out)!r}).read())\n")
    return write(tmp_path / "c.json", json.dumps({"bundles": [{"name": "Test", "path": str(vault)}],
                                                  "sync_simulator": f"python3 {sim}"}))


def test_sync_sim_rejects_malformed_simulator_output(tmp_path, vault):
    res = CliRunner().invoke(app, ["--config", str(_fake_sim(tmp_path, vault, {})), "sync-sim", "--json"])
    body = json.loads(res.stdout)
    assert res.exit_code == 2 and "integer `checked`" in body["error"]


def test_dupes_reports_unnormalizable_url(vault, monkeypatch):
    raw(vault, "a.md", "https://x/a")
    def boom(u):
        raise ValueError("bad")
    monkeypatch.setattr(dupes, "loose_norm", boom)
    (r,) = dupes.run([bundle(vault)])
    assert r.exit_code == 1 and any("could not be normalized" in f for f in r.failures)


def test_urls_module_ships_inside_package():
    from kb.urls import norm
    assert norm("https://www.youtube.com/watch?v=abc&t=3") == "youtube:abc"


# ------------------------------------------- Codex re-review 2026-10-04 (kb CLI)

def _src(vault, name, body):
    write(vault / "Raw" / name, f"---\nurl: u\n---\n{body}\n")
    return f"../../Raw/{name}"


def test_quotes_punctuation_ending_fragment_needs_boundary(vault):
    src = _src(vault, "c.md", "This uses C++17 templates and values foo-bar.")
    p = page(vault, "Wiki/summaries/c.md", '"uses C++" and "values foo-"', sources=[src])
    assert_missing_quotes(p, "uses C++", "values foo-")


def test_quotes_tiny_ellipsis_fragments_fail(vault):
    src = _src(vault, "t.md", "a bc def")
    p = page(vault, "Wiki/summaries/t.md", '"a ... bc" and "bc ... def"', sources=[src])
    assert_quote_results(p, ("a ... bc", "short"), ("bc ... def", "short"))


def test_quotes_short_quote_fails_not_warns(vault):
    src = _src(vault, "s.md", "xy")
    p = page(vault, "Wiki/summaries/s.md", '"xy"', sources=[src])
    assert_quote_results(p, ("xy", "short"))


def test_quotes_escaped_emphasis_stays_literal(vault):
    assert quotes.visible(r"beware \*danger\* here") == "beware *danger* here"
    src = _src(vault, "e.md", r"beware \*danger\* here")
    p = page(vault, "Wiki/summaries/e.md", '"beware danger here"', sources=[src])
    assert_missing_quotes(p, "beware danger here")


def test_quotes_autolinks_keep_their_url(vault):
    assert quotes.visible("alpha <https://source.example> omega") == "alpha https://source.example omega"
    src = _src(vault, "l.md", "alpha <https://source.example> omega")
    p = page(vault, "Wiki/summaries/l.md", '"alpha <https://invented.example> omega"', sources=[src])
    assert_missing_quotes(p, "alpha https://invented.example omega")


def test_quotes_hidden_html_is_not_evidence(vault):
    src = _src(vault, "x.md", "<script>Invented Guarantee</script> <span hidden>Secret claim here</span> <!-- Comment claim -->")
    p = page(vault, "Wiki/summaries/x.md", '"Invented Guarantee", "Secret claim here", "Comment claim"', sources=[src])
    assert_missing_quotes(p, "Invented Guarantee", "Secret claim here", "Comment claim")


def test_quotes_note_sentence_blockquote_is_checked(vault):
    p = qpage(vault, "> Note this guarantee is real\n\ntext\n\n> **Note:** a status callout")
    assert_missing_quotes(p, "Note this guarantee is real")


def test_quotes_inch_mark_is_not_a_quote_mark(vault):
    p = qpage(vault, 'The 5" screen is standard, and older OCR was "brittle".')
    assert_quote_results(p, ("brittle", "verified"))


def test_wiki_refs_flow_list_respects_quoted_commas():
    assert V.wiki_refs('wiki_refs: ["Wiki/A, B.md", c.md]') == ["Wiki/A, B.md", "c.md"]


def test_wiki_refs_scalar_is_rejected():
    with pytest.raises(V.RefsError):
        V.wiki_refs("wiki_refs: Wiki/a.md")


def test_check_scalar_wiki_refs_fails(vault):
    write(vault / "Raw" / "r.md", "---\nurl: u\nwiki_refs: Wiki/a.md\n---\nx\n")
    r = checks.Report("check")
    checks.check_wiki_refs(r, bundle(vault))
    assert any("must be a list" in f for f in r.failures)


def test_check_angled_link_with_space_and_anchor(vault):
    page(vault, "Wiki/summaries/s.md", "[x](<missing file.md#anchor>)")
    r = checks.Report("check")
    checks.check_links(r, bundle(vault))
    assert any("missing file.md" in f for f in r.failures)


def test_citers_labels_mentions_vs_citations(vault):
    raw(vault, "r.md", "https://a")
    page(vault, "Wiki/summaries/a.md", "see [r](../../Raw/r.md)")
    page(vault, "Wiki/summaries/b.md", "the old r.md file")
    r = citers.run(bundle(vault), "r")
    assert r.data["citing_pages"] == ["Wiki/summaries/a.md"]
    assert r.data["mentioning_pages"] == ["Wiki/summaries/b.md"]
    assert "Wiki/summaries/b.md mentions it without a citation form (link, resource:, [source: ...])" in r.warnings
    assert "Wiki/summaries/a.md cites it but is not in its wiki_refs" in r.warnings


def test_entry_json_on_typer_usage_error(monkeypatch, capsys, tmp_path, vault):
    from kb.cli import entry
    monkeypatch.setattr("sys.argv", ["kb", "--config", str(_cfg(tmp_path, vault)), "coverage", "--nope", "--json"])
    with pytest.raises(SystemExit) as ex:
        entry()
    assert ex.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_bundles_json_has_envelope(tmp_path, vault):
    out = CliRunner().invoke(app, ["--config", str(_cfg(tmp_path, vault)), "bundles", "--json"]).stdout
    assert json.loads(out)["reports"] == []


def test_check_ingest_wrapper_forwards_validator(tmp_path, vault):
    import subprocess, sys
    wrapper = Path(__file__).resolve().parents[2] / "scripts" / "check_ingest.py"
    cfg = _cfg(tmp_path, vault)
    res = subprocess.run([sys.executable, str(wrapper), str(vault), "--validator", "/nonexistent.py"],
                         capture_output=True, text=True, env={**os.environ, "KB_CONFIG": str(cfg)})
    assert res.returncode == 1 and "validator not found" in res.stdout


# ------------------------------------- Codex second re-review 2026-10-04 (kb CLI)

def test_quotes_token_boundaries_on_punctuation(vault):
    src = _src(vault, "p.md", r"It uses C++ templates. Beware \*danger\* here.")
    p = page(vault, "Wiki/summaries/p.md", '"uses C+", "danger", "uses C++ templates"', sources=[src])
    assert_quote_results(p, ("uses C+", "missing"), ("danger", "missing"), ("uses C++ templates", "verified"))


def test_quotes_angle_brackets_that_are_not_html_stay(vault):
    src = _src(vault, "g.md", "Use vector<int> here.")
    p = page(vault, "Wiki/summaries/g.md", '"Use vector<float> here" and "Use vector<int> here"', sources=[src])
    assert_quote_results(p, ("Use vector<float> here", "missing"), ("Use vector<int> here", "verified"))


def test_quotes_css_hidden_text_is_not_evidence(vault):
    src = _src(vault, "css.md", '<span style="display: none">Invented promise here</span> visible')
    p = page(vault, "Wiki/summaries/css.md", '"Invented promise here"', sources=[src])
    assert_missing_quotes(p, "Invented promise here")


@pytest.mark.parametrize("text, expected", [
    ("Use ``` for fences.", "Use ``` for fences."),
    ("(`` `foo` ``)", "(`foo`)"),
    (r"See \\`__init__`", r"See \__init__"),
    ("## Example\n    Override __init__.", "## Example Override __init__."),
    ("<!--\ncomment\n\n    -->\n\nReal text", "Real text"),
    ("1. Item\n\n    **real** <span hidden>secret</span>", "1. Item real"),
    ("```example```\n<span hidden>secret</span>", "example"),
])
def test_visible_markdown_boundaries(text, expected):
    assert quotes.visible(text) == expected


@pytest.mark.parametrize("prefix", [
    "See `a and ", "Write `` to open, ", "```example```\n", "- Item\n\n    - ",
])
def test_prose_claim_not_swallowed(prefix):
    tail = " and ``b``" if prefix.startswith("See") else " and `x`"
    found, _ = quotes.extract(prefix + '"invented claim"' + tail)
    assert [q.text for q in found] == ["invented claim"]


def test_list_blockquote_and_inline_fence_citation():
    found, _ = quotes.extract("1. Item\n\n    > Invented claim")
    assert [q.text for q in found] == ["Invented claim"]
    assert "real.md" in V.strip_fences("```example```\n[x](real.md)")


@pytest.mark.parametrize("marker", ["~~~", "```"])
def test_inline_fragments_are_not_blocks(marker):
    assert quotes.classify("Older OCR was brittle ... " + marker + "invented",
                           [("Older OCR was brittle.", "older ocr was brittle.")]) == "missing"


def test_quotes_inline_code_content_can_be_quoted(vault):
    src = _src(vault, "ic.md", "Run `kb check` before review.")
    p = page(vault, "Wiki/summaries/ic.md", '"Run kb check before review"', sources=[src])
    assert_quote_results(p, ("Run kb check before review", "verified"))


def test_quotes_digit_ending_quotation_pairs(vault):
    src = _src(vault, "v.md", "the guide says version 2 is current")
    p = page(vault, "Wiki/summaries/v.md", 'The source says "version 2" exactly.', sources=[src])
    assert_quote_results(p, ("version 2", "verified"))


def test_quotes_checks_actually_ran(vault):
    # Codex: tests asserting only verified == 0 could pass if extraction skipped the quote.
    src = _src(vault, "r.md", "real text here")
    p = page(vault, "Wiki/summaries/r.md", 'one "invented claim here" only', sources=[src])
    assert_missing_quotes(p, "invented claim here")


def test_cli_rejects_empty_ignore(tmp_path, vault):
    src = _src(vault, "r.md", "real text here")
    pg = page(vault, "Wiki/summaries/r.md", '"invented claim here"', sources=[src])
    res = CliRunner().invoke(app, ["quotes", str(pg), "--ignore", "", "--json"])
    assert res.exit_code == 2 and json.loads(res.stdout)["status"] == "error"


def test_cli_rejects_invalid_since(tmp_path, vault):
    for bad in ["not-a-date", "2026-02-30", "9999-99-99"]:
        res = CliRunner().invoke(app, ["--config", str(_cfg(tmp_path, vault)), "check", "Test", "--since", bad, "--json"])
        assert res.exit_code == 2, bad


def test_citation_needs_the_raw_target_and_live_context(vault):
    raw(vault, "foo.md", "https://a")
    for i, body in enumerate(["[self](foo.md)", "[w](../Wiki/foo.md)",
                              "```\nresource: ../../Raw/foo.md\n```", "<!-- [x](../../Raw/foo.md) -->"]):
        pg = page(vault, f"Wiki/summaries/n{i}.md", body)
        assert "foo.md" not in V.cited_raw_files(vault, pg), body
    assert "foo.md" in V.cited_raw_files(vault, page(vault, "Wiki/summaries/y.md", "[x](../../Raw/foo.md)"))


def test_config_relative_bundle_path_resolves_from_config_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("KB_VAULT_ROOT", raising=False)
    proj = tmp_path / "proj"
    (proj / "vault" / "Raw").mkdir(parents=True)
    write(proj / "knowledge-ingest.config.json", json.dumps({"bundles": [{"name": "V", "path": "vault"}]}))
    monkeypatch.chdir(tmp_path)
    cfg = config.load(str(proj / "knowledge-ingest.config.json"))
    assert cfg.bundles[0].path == proj / "vault"


def test_missing_bundle_or_raw_folder_is_a_failure(tmp_path):
    empty = tmp_path / "NoRaw"
    empty.mkdir()
    for r in [coverage.run(config.Bundle("x", empty)), coverage.run(config.Bundle("y", tmp_path / "nope")),
              dupes.run([config.Bundle("z", empty)])[0]]:
        assert r.exit_code == 1


def test_config_field_types_are_validated(tmp_path, vault):
    bad = write(tmp_path / "c.json", json.dumps({"bundles": [{"name": 3, "path": str(vault)}]}))
    res = CliRunner().invoke(app, ["--config", str(bad), "coverage", "--json"])
    assert res.exit_code == 2 and json.loads(res.stdout)["status"] == "error"


def test_yaml_wiki_refs_forms():
    assert V.wiki_refs("wiki_refs:\n- Wiki/a.md\n") == ["Wiki/a.md"]            # unindented list
    assert V.wiki_refs('wiki_refs:\n  - "Wiki/a.md" # c\n') == ["Wiki/a.md"]  # quoted + comment
    assert V.fm_value('url: "https://x.test/a" # note', "url") == "https://x.test/a"


def test_invalid_yaml_frontmatter_fails_check(vault):
    write(vault / "Raw" / "bad.md", "---\nurl: [unclosed\n---\nx\n")
    r = checks.Report("check")
    checks.check_readable(r, bundle(vault))
    assert any("not valid YAML" in f for f in r.failures)


def test_invalid_utf8_fails_check(vault):
    (vault / "Raw" / "bin.md").write_bytes(b"---\nurl: u\n---\n\xff\xfe bad\n")
    r = checks.Report("check")
    checks.check_readable(r, bundle(vault))
    assert any("not valid UTF-8" in f for f in r.failures)


def test_link_extractor_forms():
    t = ("[a](<x y.md#s> 'T') [b](p(1).md) [c][r]\n[r]: ref.md \"t\"\n"
         "\\[not](esc.md) `[code](c.md)`\n```\n[fence](f.md)\n```\n[h](HTTPS://e.test/x.md)")
    assert V.md_link_targets(t) == ["x y.md", "p(1).md", "ref.md"]


def test_dupes_missing_or_empty_url_fails(vault):
    write(vault / "Raw" / "nourl.md", "---\ntitle: t\n---\nx\n")
    write(vault / "Raw" / "empty.md", "---\nurl: https://\n---\nx\n")
    (r,) = dupes.run([bundle(vault)])
    assert r.exit_code == 1 and len(r.failures) == 2


def test_sync_sim_must_prove_requested_drop(tmp_path, vault):
    d = str(vault / "Raw" / "x.md")
    for output, needle in [({"checked": 0, "writes": [], "dropped": [d]}, "checked 0"),
                           ({"checked": 3, "writes": [], "dropped": []}, "did not apply")]:
        res = CliRunner().invoke(app, ["--config", str(_fake_sim(tmp_path, vault, output)),
                                       "sync-sim", "--drop", d, "--json"])
        body = json.loads(res.stdout)
        assert res.exit_code == 2 and body["status"] == "error" and needle in body["error"], body


def test_sync_sim_missing_executable_is_config_error(tmp_path, vault):
    cfg = write(tmp_path / "c.json", json.dumps({"bundles": [{"name": "Test", "path": str(vault)}],
                                                 "sync_simulator": "/no/such/simulator"}))
    res = CliRunner().invoke(app, ["--config", str(cfg), "sync-sim", "--json"])
    assert res.exit_code == 2 and json.loads(res.stdout)["status"] == "error"


def test_json_envelope_records_config_and_note(tmp_path, vault):
    cfg = _cfg(tmp_path, vault)
    out = json.loads(CliRunner().invoke(app, ["--config", str(cfg), "coverage", "--json"]).stdout)
    assert out["config"] == str(cfg.resolve()) and "independent review" in out["note"]
    assert out["reports"][0]["bundle_path"] == str(vault)


# ------------------------------------------- Codex post-publish review 2026-10-04

def test_citations_resolve_targets_and_ignore_dead_context(vault):
    page_dir = vault / "Wiki" / "summaries"
    raw(vault, "foo.md", "https://a")
    cases = {
        "code": "`[x](../../Raw/foo.md)`",
        "indented_fence": "   ```\n[x](../../Raw/foo.md)\n   ```",
        "unclosed_fence": "```\n[x](../../Raw/foo.md)",
        "strike": "~~[x](../../Raw/foo.md)~~",
        "hidden": '<div hidden><div>x</div>[x](../../Raw/foo.md)</div>',
        "other_vault": "[x](../../../Other/Raw/foo.md)",
    }
    for name, body in cases.items():
        pg = page(vault, f"Wiki/summaries/{name}.md", body)
        assert "foo.md" not in V.cited_raw_files(vault, pg), name
    good = page(vault, "Wiki/summaries/good.md", "[x](../../Raw/foo.md) and `[source: foo.md]`")
    assert "foo.md" in V.cited_raw_files(vault, good)


def test_index_coverage_is_exact_not_substring(vault):
    page(vault, "Wiki/concepts/Model.md", "x")
    page(vault, "Wiki/concepts/Models.md", "x")
    write(vault / "Wiki" / "index.md", "# Index\n\n- [Models](concepts/Models.md)\n")
    r = checks.Report("check")
    checks.check_index(r, bundle(vault))
    assert any("Model.md" in f for f in r.failures) and not any("Models.md" in f for f in r.failures)


def test_quotes_nested_hidden_html_not_evidence(vault):
    src = _src(vault, "n.md", '<div style="display:none"><div>secret one</div> secret two here</div> visible')
    p = page(vault, "Wiki/summaries/n.md", '"secret two here"', sources=[src])
    assert_missing_quotes(p, "secret two here")


def test_quotes_reversed_or_nested_curly_quotes_fail(vault):
    for body in ["”invented guarantee here“", "“outer “inner” unchecked tail”"]:
        p = qpage(vault, body)
        r = quotes.run(p, None, [])
        assert r.exit_code == 1 and any("curly" in f for f in r.failures), body


def test_quotes_sources_frontmatter_must_be_typed(vault):
    write(vault / "Wiki" / "summaries" / "m.md",
          "---\ntype: summary\nsources:\n  metadata:\n    resource: ../../Raw/x.md\n---\n\"some quoted words\"\n")
    r = quotes.run(vault / "Wiki" / "summaries" / "m.md", None, [])
    assert r.exit_code == 1 and any("`sources` must be a list, got dict" in f for f in r.failures)


@pytest.mark.parametrize("text,expected", [
    ("a_b_c", "a_b_c"), ("a__b__c", "a__b__c"),
    # CommonMark reads an asterisk inside a word as emphasis: a reader sees an italic "y".
    ("x*y*z", "xyz"), ("x*y", "x*y"), ("x * y * z", "x * y * z"),
])
def test_quotes_read_in_word_delimiters_as_commonmark_does(text, expected):
    assert quotes.visible(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("**term**s", "terms"), ("__term__", "term"), ("a__b__ c", "a__b__ c"),
    ("a __b__c", "a __b__c"), ("a__b__c __bold__", "a__b__c bold"),
])
def test_quotes_strong_markup_respects_identifier_boundaries(text, expected):
    assert quotes.visible(text) == expected


def test_quotes_strip_markup_on_the_page(vault):
    p = qpage(vault, '"Older **OCR** was brittle." and "[HTML](https://example.org) is one of the most popular"')
    assert_quote_results(p, ("Older **OCR** was brittle.", "verified"),
                         ("HTML is one of the most popular", "verified"))


@pytest.mark.parametrize("command,bad_file", [
    ("quotes", "page"), ("coverage", "page"), ("coverage", "raw"),
    ("dupes", "raw"), ("citers", "page"), ("citers", "raw"),
])
def test_invalid_utf8_cannot_pass_as_clean(vault, command, bad_file):
    raw(vault, "evidence.md", "https://example.org")
    p = page(vault, "Wiki/summaries/example.md", "[source](../../Raw/evidence.md)",
             sources=["../../Raw/evidence.md"])
    bad = p if bad_file == "page" else vault / "Raw/evidence.md"
    bad.write_bytes(bad.read_bytes() + b"\x93invented claim\x94")
    b = bundle(vault)
    result = {
        "quotes": lambda: quotes.run(p, None, []),
        "coverage": lambda: coverage.run(b),
        "dupes": lambda: dupes.run([b])[0],
        "citers": lambda: citers.run(b, "evidence"),
    }[command]()
    assert result.exit_code == 1
    assert any("UTF-8" in f and bad.name in f for f in result.failures)


@pytest.mark.parametrize("text,expected", [
    ("a __b__c __bold__", "a __b__c bold"),
    ("cost is O(2**n) and **very fast**", "cost is O(2**n) and very fast"),
    ("a _b_c _italic_", "a _b_c italic"),
    ("Pass *args for *extra* options.", "Pass *args for extra options."),
    ("***term***s", "terms"),
    ("Override `__init__` and `__call__`.", "Override __init__ and __call__."),
    ("Compute `x**2 + y**2`.", "Compute x**2 + y**2."),
    ("\u0060\u0060\u0060py\n__init__\n\u0060\u0060\u0060", "__init__"),
])
def test_markup_does_not_change_literal_evidence(text, expected):
    assert quotes.visible(text) == expected


@pytest.mark.parametrize("code", [
    "~~~python\n{}\n~~~", "```\n{}", "    {}", "\t{}", "   ~~~~\n{}\n~~~~~",
    "````python\n```\n{}\n````", "```\n~~~\n{}\n```", "```\n{}\n```",
])
def test_source_code_preserves_literal_evidence(vault, code):
    literal = "Override __init__ and __call__."
    source = _src(vault, "literal.md", code.format(literal))
    changed = "Override init and call."
    verbatim = "Override `__init__` and `__call__`."
    p = page(vault, "Wiki/summaries/code.md", f'"{changed}" and "{verbatim}"', sources=[source])
    assert_quote_results(p, (changed, "missing"), (verbatim, "verified"))


@pytest.mark.parametrize("code", ["~~~\n{}\n~~~", "    {}", "````\n```\n{}\n````"])
def test_page_code_does_not_create_a_quotation(code):
    rows, failures = quotes.extract(code.format('"example only"') + '\n\n"real quotation"', 0)
    assert not failures
    assert [(q.text, q.line) for q in rows] == [("real quotation", len(code.splitlines()) + 2)]


def test_literal_code_cannot_verify_a_changed_quote(vault):
    src = _src(vault, "code.md", "Override `__init__` and `__call__`.")
    p = page(vault, "Wiki/summaries/code.md",
             '"Override init and call." and "Override `__init__` and `__call__`."', sources=[src])
    r = quotes.run(p, None, [])
    assert [item["verdict"] for item in r.data["quotes"]] == ["missing", "verified"]
    assert r.exit_code == 1 and len(r.failures) == 1 and "Override init and call." in r.failures[0]


def test_unclosed_strike_does_not_hide_a_live_citation():
    text = V.citable_text("~~unclosed [x](../../Raw/foo.md) ~~struck~~")
    assert "foo.md" in text and "struck" not in text


@pytest.mark.parametrize("command", ["check", "sync-sim"])
def test_non_utf8_command_output_is_reported_as_json(tmp_path, vault, command):
    script = write(tmp_path / "tool.py", "import sys\nsys.stdout.buffer.write(bytes([255]))\n")
    cfg = _cfg(tmp_path, vault)
    data = json.loads(cfg.read_text())
    data.update(validator=str(script), sync_simulator='python3 "tool.py"')
    cfg.write_text(json.dumps(data))
    args = ["check", "Test"] if command == "check" else ["sync-sim"]
    result = CliRunner().invoke(app, ["--config", str(cfg), *args, "--json"])
    assert result.exit_code == (1 if command == "check" else 2)
    report = json.loads(result.stdout)
    messages = report["reports"][0]["failures"] if command == "check" else [report["error"]]
    assert any("utf-8" in message.lower() for message in messages)


def test_invalid_utf8_config_is_a_json_usage_error(tmp_path):
    path = tmp_path / "bad-config.json"
    path.write_bytes(b'{"bundles": [], "name": "\xff"}')
    res = CliRunner().invoke(app, ["--config", str(path), "coverage", "--json"])
    assert res.exit_code == 2
    error = json.loads(res.stdout)
    assert error["status"] == "error" and "bad-config.json" in error["error"]
    assert "utf-8" in error["error"].lower()


def test_quotes_undecodable_source_fails(vault):
    (vault / "Raw" / "bad.md").write_bytes(b"---\nurl: u\n---\nreal words here \xff\n")
    p = page(vault, "Wiki/summaries/b.md", '"real words here"', sources=["../../Raw/bad.md"])
    r = quotes.run(p, None, [])
    assert r.exit_code == 1 and any("not valid UTF-8" in f and "bad.md" in f for f in r.failures)
    assert [(q["quote"], q["verdict"]) for q in r.data["quotes"]] == [("real words here", "missing")]
    assert r.data["counts"]["verified"] == 0 and r.data["counts"]["missing"] == 1
    assert any("MISSING from permitted sources" in f for f in r.failures)


def test_sync_sim_requested_drop_reported_missing_fails(tmp_path, vault):
    d = str(vault / "Raw" / "typo.md")
    cfg = _fake_sim(tmp_path, vault, {"checked": 1, "dropped": [d], "dropped_missing": [d], "writes": []})
    res = CliRunner().invoke(app, ["--config", str(cfg), "sync-sim", "--drop", d, "--json"])
    body = json.loads(res.stdout)
    assert res.exit_code == 1 and body["status"] == "fail"
    assert any("does not exist" in f for f in body["reports"][0]["failures"])


def test_dupes_non_http_identity_fails(vault):
    for i, u in enumerate(["N/A", "not a url", "ftp://example.test/x"]):
        write(vault / "Raw" / f"u{i}.md", f"---\nurl: {u}\n---\nx\n")
    (r,) = dupes.run([bundle(vault)])
    assert len([f for f in r.failures if "not an http(s) URL" in f]) == 3


def test_uncited_ok_requires_a_reason(tmp_path, vault):
    cfg = write(tmp_path / "c.json", json.dumps({"bundles": [{"name": "T", "path": str(vault),
                                                              "uncited_ok": {"foo.md": "  "}}]}))
    res = CliRunner().invoke(app, ["--config", str(cfg), "coverage", "--json"])
    assert res.exit_code == 2


# ------------------------------------------------ portable paths (2026-10-04)

def test_vault_root_and_env_override(tmp_path, monkeypatch):
    proj, home_vaults, other = tmp_path / "proj", tmp_path / "home" / "KM", tmp_path / "elsewhere"
    for root in (home_vaults, other):
        (root / "V" / "Raw").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("KB_VAULT_ROOT", raising=False)
    cfg_file = write(proj / "knowledge-ingest.config.json",
                     json.dumps({"vault_root": "~/KM", "bundles": [{"name": "V", "path": "V"}]}))
    assert config.load(str(cfg_file)).bundles[0].path == home_vaults / "V"
    monkeypatch.setenv("KB_VAULT_ROOT", str(other))
    assert config.load(str(cfg_file)).bundles[0].path == other / "V"


def test_paths_expand_env_vars_and_reject_undefined(tmp_path, monkeypatch):
    (tmp_path / "x" / "V" / "Raw").mkdir(parents=True)
    monkeypatch.setenv("MY_VAULTS", str(tmp_path / "x"))
    good = write(tmp_path / "a.json", json.dumps({"bundles": [{"name": "V", "path": "$MY_VAULTS/V"}]}))
    assert config.load(str(good)).bundles[0].path == tmp_path / "x" / "V"
    bad = write(tmp_path / "b.json", json.dumps({"bundles": [{"name": "V", "path": "$NOT_SET_ANYWHERE/V"}]}))
    with pytest.raises(config.ConfigError):
        config.load(str(bad))


# ------------------------------------- quotations and CommonMark blocks (2026-12-25)

def test_a_code_span_over_several_lines_keeps_its_literal_text(vault):
    src = _src(vault, "span.md", "`start\nOverride __init__ and __call__.\nend`")
    verbatim = "Override `__init__` and `__call__`."
    p = page(vault, "Wiki/summaries/span.md", f'"Override init and call." and "{verbatim}"', sources=[src])
    assert_quote_results(p, ("Override init and call.", "missing"), (verbatim, "verified"))


@pytest.mark.parametrize("body, expected", [
    ("- Outer\n  - > invented claim", [("invented claim", 2)]),
    ("- > real words\n  > more words", [("real words more words", 1)]),
    ("> real words\ncontinued here", [("real words continued here", 1)]),
    ("> first\n>\n> second", [("first second", 1)]),
    ("> one\n\n> two", [("one", 1), ("two", 3)]),
])
def test_a_blockquote_is_taken_whole_wherever_it_starts(body, expected):
    found, problems = quotes.extract(body)
    assert not problems
    assert [(q.text, q.line, q.kind) for q in found] == [(text, line, "blockquote") for text, line in expected]


@pytest.mark.parametrize("body", ['`code\n"real words"`', '<pre>\n"real words"\n</pre>', "> ```\n> \"real words\"\n> ```"])
def test_quote_marks_in_literal_text_make_no_quotation(body):
    assert quotes.extract(body) == ([], [])


def test_code_inside_a_quotation_stays_in_it(vault):
    src = _src(vault, "inner.md", "real words")
    p = page(vault, "Wiki/summaries/inner.md", '"real `"fake"` words"', sources=[src])
    assert_quote_results(p, ('real `"fake"` words', "missing"))


@pytest.mark.parametrize("literal", ["[label](url)", "<b>bold</b>", "<https://example.com>"])
def test_markup_inside_quoted_code_is_literal(vault, literal):
    text = f"Use `{literal}` now."
    src = _src(vault, "markup.md", text)
    p = page(vault, "Wiki/summaries/markup.md", f'"{text}"\n\n> {text}', sources=[src])
    assert_quote_results(p, (text, "verified"), (text, "verified"))


def test_each_quotation_reports_its_own_line(vault):
    _src(vault, "lines.md", "real words")
    p = write(vault / "Wiki" / "summaries" / "lines.md",
              '---\nfoo: bar\n\n---\n"real words"\n"real words" and "real words"\n\n- item\n  "real words"\n')
    r = quotes.run(p, [vault / "Raw" / "lines.md"], [])
    assert [row["line"] for row in r.data["quotes"]] == [5, 6, 6, 9]


def test_quote_marks_pair_inside_one_block_only():
    found, problems = quotes.extract('- "opened here\n- closed there"')
    assert found == [] and [p.split(":")[0] for p in problems] == ["line 1", "line 2"]


def test_strip_fences_keeps_each_line_ending():
    assert V.strip_fences("a\r\n~~~\r\ncode\r\n~~~\r\nb\r\n") == "a\r\nb\r\n"
    assert V.strip_fences("a\rb\n```\nc\n```\n") == "a\rb\n"


def test_a_code_span_ends_with_its_paragraph():
    found, problems = quotes.extract('> see `this\n>\n> "invented claim" and `that')
    assert not problems
    assert [q.text for q in found] == ['see `this "invented claim" and `that']
    found, _ = quotes.extract('- see `this\n- "invented claim" and `that')
    assert [(q.text, q.line) for q in found] == [("invented claim", 2)]


def test_text_removed_over_a_line_end_leaves_no_space_in_the_quotation():
    """A code span or a link target that runs over a line end: the words on both sides stay as written."""
    found, problems = quotes.extract('"Run `foo\nbar`now."')
    assert not problems
    assert [q.text for q in found] == ["Run `foo bar`now."]
    found, _ = quotes.extract('"real [words](\nurl)here"')
    assert [q.text for q in found] == ["real wordshere"]
    found, _ = quotes.extract('"real [models](\nurl)s here" and\n"the next one"')
    assert [(q.text, q.line) for q in found] == [("real modelss here", 1), ("the next one", 3)]


def test_text_after_a_closing_literal_html_tag_is_checked():
    for page, expected in (
        ('<pre>sample</pre> "invented claim"', [("invented claim", 1)]),
        ('<script>foo()</script> "invented claim"', [("invented claim", 1)]),
        ('<pre>\ncode\n</pre> "real words"', [("real words", 3)]),
        ('<div>\n<pre>\n"real words"\n</pre>\n</div>', []),
        ('<div>\n<pre>\n"code"\n</pre>\n"real words"\n</div>', [("real words", 5)]),
        ('<pre>\n"never closed"', [("never closed", 2)]),  # without its end, it can exempt no quotation
    ):
        found, problems = quotes.extract(page)
        assert not problems, page
        assert [(q.text, q.line) for q in found] == expected, page


def test_a_blockquote_reports_the_line_of_its_first_text():
    for page, line in (('> ```\n> code\n> ```\n> real words', 4), ('>\n> real words', 2),
                       ('> real words\n> more', 1), ('intro\n\n> <pre>\n> code\n> </pre> real words', 5),
                       ('- item\n  > `a\n  > b` real words', 2)):
        found, _ = quotes.extract(page)
        assert [(q.kind, q.line) for q in found] == [("blockquote", line)], page


# --- text in HTML code is literal, in a source and on a page (hold on e24021e, 2026-12-25) ---

HTML_CODE = ["<pre>\n{}\n</pre>", "<pre>{}</pre>", "<code>{}</code>", "Read this: <code>{}</code> first.",
             '<pre class="x">\n{}\n</pre>\n\nMore text.', "<PRE>\n{}\n</PRE>", "<pre>\n{}",
             "<pre><code>{}</code></pre>", '<pre>\n<code class="language-python">{}</code>\n</pre>',
             '<code title="a > b">{}</code>', '<code class="x\ny">{}</code>', "<code>a <code>b</code> {}</code>",
             # In a source, a tag without its closing tag still holds code (hold on 0fe9ed0, 2026-12-25).
             "<code>{}", "Read this: <code>{}\nMore.", "A <code>stray tag.\n\nThen <code>{}</code> again."]


@pytest.mark.parametrize("form", HTML_CODE)
def test_a_changed_quotation_does_not_match_text_in_html_code(vault, form):
    src = _src(vault, "htmlcode.md", form.format("Override __init__ and __call__."))
    changed = page(vault, "Wiki/summaries/changed.md", '"Override init and call."', sources=[src])
    assert_quote_results(changed, ("Override init and call.", "missing"))
    # A page quotes the identifiers as code. Written bare, `__init__` is bold "init" on the page too.
    for n, written in enumerate(('"Override `__init__` and `__call__`."',
                                 '"Override <code>__init__</code> and <code>__call__</code>."')):
        same = page(vault, f"Wiki/summaries/same{n}.md", written, sources=[src])
        assert_quote_results(same, (written[1:-1], "verified"))


def test_emphasis_outside_html_code_is_still_removed(vault):
    src = _src(vault, "mixed.md", "The **real** words and <code>a_b_c</code> here.\n\n<pre>\nx\n</pre>\nThe *last* words.")
    p = page(vault, "Wiki/summaries/mixed.md", '"The real words and a_b_c here." and "The last words."', sources=[src])
    assert_quote_results(p, ("The real words and a_b_c here.", "verified"), ("The last words.", "verified"))


def test_quote_marks_in_html_code_start_no_quotation():
    for page_text, expected in (
        ('<code>"real words"</code>', []),
        ('Run <code>echo "real words"</code> and "check the output".', [("check the output", 1)]),
        ('"Use <code>say "hi"</code> now."', [('Use <code>say "hi"</code> now.', 1)]),
        ('"Keep <code>a `b` c</code> and\n<code>d\ne</code>f." then\n"the next one"',
         [("Keep <code>a `b` c</code> and <code>d e</code>f.", 1), ("the next one", 4)]),
    ):
        found, problems = quotes.extract(page_text)
        assert not problems, page_text
        assert [(q.text, q.line) for q in found] == expected, page_text


# --- tags are read as HTML writes them (independent review of 8b5351b, 2026-12-25) ---

@pytest.mark.parametrize("source", [
    "<code hidden>Secret token</code>", "<pre hidden>Secret token</pre>",
    '<code style="display:none">Secret token</code>', '<code aria-hidden="true">Secret token</code>',
    "<pre>Run <!-- Secret token --> alpha now.</pre>",
    "<pre>Run <span hidden> Secret token </span> alpha now.</pre>",
    '<code title="x > Secret token ">Public</code>',
    # After round two of the review: ">" in a title before `hidden`, and hidden text between backticks.
    '<code title="x > y" hidden>Secret token</code>',
    '<pre>Run <span title="x > y" hidden>Secret token</span> now.</pre>',
    "<pre>`<span hidden> Secret token </span>`</pre>", "<pre>`<!-- Secret token -->`</pre>",
    '<span hidden="">Secret token</span>', "<DIV HIDDEN>Secret token</DIV>",
    '<span class="note hidden">Secret token</span>', "<span aria-hidden='true'>Secret token</span>",
    # A tag with a quote left open keeps the wider reading, so its text stays hidden.
    '<span hidden class="x>Secret token</span>',
    # A value without quotes hides as well (hold on 0fe9ed0, 2026-12-25).
    "<span class=hidden>Secret token</span>", "<span id=a class=note-hidden>Secret token</span>",
    "<span style=display:none>Secret token</span>", "<span style=color:red;visibility:hidden>Secret token</span>",
    "<span aria-hidden=true>Secret token</span>",
    # A space in the value, and "hidden" as a word of a class name (review of ebb0a62, 2026-12-25).
    '<span aria-hidden="true ">Secret token</span>', '<span class="hidden_note">Secret token</span>',
    '<span class="sm:hidden">Secret token</span>',
    # A tag written in a code span inside <code> is text. It closes no hidden element.
    "<span hidden><code>`</span>` Secret token</code></span>",
    # Two backslashes are one backslash, and the tag after them is a tag: its title is no evidence.
    'Use \\\\<span title="Secret token">Public</span>',
    # A link or an image after a <code> with no closing tag is still one.
    '<code>Run [docs](url "Secret token")', "<code>Run ![Secret token](a.png)",
])
def test_hidden_text_in_html_code_is_no_evidence(vault, source):
    p = page(vault, "Wiki/summaries/hidden.md", '"Secret token"', sources=[_src(vault, "hidden.md", source)])
    assert_quote_results(p, ("Secret token", "missing"))


@pytest.mark.parametrize("source", [
    "<pre><code>Run alpha now.</code></pre>", '<pre><code class="language-python">Run alpha now.</code></pre>',
    '<pre>Run <span class="name">alpha</span> now.</pre>', "<code><pre>Run alpha now.</pre></code>",
    '<code title="a > b">Run alpha now.</code>', '<code class="x\ny">Run alpha now.</code>',
    "<pre>Run <span hidden>secret</span>alpha now.</pre>",
])
def test_a_tag_inside_html_code_is_markup_and_no_evidence(vault, source):
    src = _src(vault, "tags.md", source)
    for n, (written, verdict) in enumerate((('"Run alpha now."', "verified"),
                                            ('"Run <code>alpha</code> now."', "verified"),
                                            # This page shows the tag as text. The source has no such text.
                                            ('"`<code>Run alpha now.</code>`"', "missing"))):
        p = page(vault, f"Wiki/summaries/tags{n}.md", written, sources=[src])
        assert_quote_results(p, (written[1:-1], verdict))


@pytest.mark.parametrize("written", [
    'Literal \\<code> "invented claim" then <code>sample</code>.',
    '<!-- <code> --> "invented claim" <code>sample</code>',
    'Use <code-example> "invented claim" </code-example> and <code>sample</code>.',
    '<div>\n<!-- <code> -->\n"invented claim"\n<code>sample</code>\n</div>',
    'See <span title="<code>"> "invented claim" </span> and <code>sample</code>.',
    '[ref](url "<code>") "invented claim" and <code>sample</code>.',
    '![alt](url "<code>") "invented claim" and <code>sample</code>.',
    '[ref](url "<pre>") "invented claim".',
    'See <pre>sample and "invented claim".',
    '<div>\n<!-- <pre> -->\n"invented claim"\n</div>',
    '<div>\n<pre-x>\n"invented claim"\n</div>',
    '<div>\n<span title="<script>">\n"invented claim"\n</div>',
])
def test_text_that_only_names_a_code_tag_hides_no_quotation(vault, written):
    p = page(vault, "Wiki/summaries/named.md", written, sources=[_src(vault, "real.md", "real words")])
    assert_quote_results(p, ("invented claim", "missing"))


def test_a_custom_element_is_not_html_code(vault):
    src = _src(vault, "custom.md", "<code-block>Run **alpha** now.</code-block>")
    p = page(vault, "Wiki/summaries/custom.md", '"Run alpha now."', sources=[src])
    assert_quote_results(p, ("Run alpha now.", "verified"))


def test_a_quoted_attribute_value_can_hold_a_greater_than_sign(vault):
    src = _src(vault, "attr.md", "Use alpha now.")
    written = '"Use <code title="a > b">alpha</code> now."'
    p = page(vault, "Wiki/summaries/attr.md", written, sources=[src])
    assert_quote_results(p, (written[1:-1], "verified"))
    # The text that the old pattern left of that tag is no evidence.
    leftover = page(vault, "Wiki/summaries/leftover.md", written, sources=[_src(vault, "leftover.md", 'Use b">alpha now.')])
    assert_quote_results(leftover, (written[1:-1], "missing"))


def test_nested_html_code_is_one_element(vault):
    src = _src(vault, "nest.md", "Use foo bar baz now.")
    written = '"Use <code>foo <code>bar</code> baz</code> now."'
    p = page(vault, "Wiki/summaries/nest.md", written, sources=[src])
    assert_quote_results(p, (written[1:-1], "verified"))
    # Quote marks inside the outer element open no quotation, after the inner closing tag too.
    written = '"Use <code>foo <code>bar</code> "invented claim"</code> now."'
    found, problems = quotes.extract(written)
    assert not problems and [(q.text, q.line) for q in found] == [(written[1:-1], 1)]


def test_a_line_end_inside_removed_markup_still_counts():
    for page_text, expected in (
        ('[ref](url "<code>long\nurl</code>") "real words"', [("real words", 2)]),
        ('[ref](url "<code>long\nurl</code>")\n"real words"', [("real words", 3)]),
        ('"real <span\n class="x">words</span>" then\n"other words"', [("real words", 1), ("other words", 3)]),
        # A blockquote reports the line of its first text, which an opening tag or an empty element can precede.
        ("> <code>\n> real words</code>", [("<code> real words</code>", 2)]),
        ("> <code></code>\n> real words", [("real words", 2)]),
        ("> <code>\n> sample\n> </code>\n> real words", [("<code> sample </code> real words", 2)]),
        ('"<code></code>"', []),
    ):
        found, problems = quotes.extract(page_text)
        assert not problems, page_text
        assert [(q.text, q.line) for q in found] == expected, page_text


@pytest.mark.parametrize("number", ["0", "1"])
def test_private_use_characters_in_the_text_make_no_placeholder(vault, number):
    """Removing the two tags joins the characters around them. That text must stand in for no code."""
    marks = "\ue001<b></b>\ue001" + number + "\ue001<b></b>\ue001"
    src = _src(vault, "marks.md", f"Use <code>abc</code> {marks} now.")
    p = page(vault, "Wiki/summaries/marks.md", '"Use <code>abc</code> abc now."', sources=[src])
    assert_quote_results(p, ("Use <code>abc</code> abc now.", "missing"))
    src = _src(vault, "plain.md", "Use abc abc now.")
    p = page(vault, "Wiki/summaries/plain.md", f'"Use <code>abc</code> {marks} now."', sources=[src])
    assert_quote_results(p, (f"Use <code>abc</code> {marks.replace('<b></b>', '')} now.", "missing"))


# --- second review round of the tag reader (5e3f43e, 2026-12-25) ---

@pytest.mark.parametrize("source", [
    '<code aria-hidden="false">Run alpha now.</code>', '<code title="hidden example">Run alpha now.</code>',
    '<span title="hidden example">Run alpha now.</span>', '<span data-hidden="1">Run alpha now.</span>',
    "<span class=unhidden style=color:red>Run alpha now.</span>", "<span title=hidden>Run alpha now.</span>",
    '<span class="hiddenness">Run alpha now.</span>',
])
def test_only_an_attribute_that_hides_makes_text_hidden(vault, source):
    p = page(vault, "Wiki/summaries/shown.md", '"Run alpha now."', sources=[_src(vault, "shown.md", source)])
    assert_quote_results(p, ("Run alpha now.", "verified"))


def test_backticks_inside_pre_protect_no_tag(vault):
    src = _src(vault, "ticks.md", "<pre>Run `<span>alpha</span>` now.</pre>")
    written = '"Run <code>`alpha`</code> now."'
    p = page(vault, "Wiki/summaries/ticks.md", written, sources=[src])
    assert_quote_results(p, (written[1:-1], "verified"))
    # Outside <pre> and <code>, a code span still shows a tag as text.
    src = _src(vault, "span.md", "Write `<span hidden>x y z</span>` to hide it.")
    written = '"`<span hidden>x y z</span>`"'
    p = page(vault, "Wiki/summaries/span.md", written, sources=[src])
    assert_quote_results(p, (written[1:-1], "verified"))


def test_a_tag_after_a_backslash_is_text(vault):
    written = '"Use \\<code> now."'
    for n, (source, verdict) in enumerate((("Use `<code>` now.", "verified"), ("Use \\<code> now.", "verified"),
                                           ("Use \\ now.", "missing"))):
        p = page(vault, f"Wiki/summaries/escaped{n}.md", written, sources=[_src(vault, f"escaped{n}.md", source)])
        assert_quote_results(p, (written[1:-1], verdict))
    src = _src(vault, "both.md", "Use `<b>` and bold now.")
    p = page(vault, "Wiki/summaries/both.md", '"Use \\<b> and <b>bold</b> now."', sources=[src])
    assert_quote_results(p, ("Use \\<b> and bold now.", "verified"))


# --- hold on 0fe9ed0 (2026-12-25): values without quotes, and a <code> without its closing tag ---

def test_an_unclosed_code_tag_in_a_source_ends_with_its_paragraph(vault):
    src = _src(vault, "open.md", "<code>Override __init__.\n\nThe **real** words here, and `__call__`.")
    p = page(vault, "Wiki/summaries/open.md", '"The real words here" and "Override init."', sources=[src])
    assert_quote_results(p, ("The real words here", "verified"), ("Override init.", "missing"))


def test_an_unclosed_code_tag_on_a_page_hides_no_quotation(vault):
    src = _src(vault, "real2.md", "real words")
    p = page(vault, "Wiki/summaries/openpage.md", 'See <code>sample and "invented claim".', sources=[src])
    assert_quote_results(p, ("invented claim", "missing"))


def test_a_citation_in_an_element_hidden_without_quotes_does_not_count():
    text = 'a <span class=hidden>[x](../../Raw/one.md)</span> b <span title="hidden">[y](../../Raw/two.md)</span>'
    assert V.md_link_targets(text) == ["../../Raw/two.md"]


# --- review of ebb0a62 (2026-12-25): backslashes in pairs, and where an unclosed <code> ends ---

@pytest.mark.parametrize("quote, reported, source, verdict", [
    # A page loses the tags of a quotation before it reports it, so the first quotation reads "\\\\bold".
    ('Use \\\\<b>bold</b> now.', 'Use \\\\bold now.', "Use `\\`<b>bold</b> now.", "verified"),
    ('Use \\\\\\<code> now.', 'Use \\\\\\<code> now.', "Use `\\<code>` now.", "verified"),
    ('Use \\\\Public', 'Use \\\\Public', 'Use \\\\<span title="Secret token">Public</span>', "verified"),
    ("Use init.", "Use init.", "Use \\\\<code>__init__</code>.", "missing"),
])
def test_backslashes_escape_a_tag_only_in_odd_numbers(vault, quote, reported, source, verdict):
    src = _src(vault, "slashes.md", source)
    p = page(vault, "Wiki/summaries/slashes.md", f'"{quote}"', sources=[src])
    assert_quote_results(p, (reported, verdict))


def test_an_unclosed_code_tag_in_a_source_runs_to_the_next_blank_line(vault):
    # The stricter reading: a heading or a list straight after the tag is still read as code. Ending the
    # code at each block put a mark inside tags that run over a line end (fallback review, 2026-12-25).
    src = _src(vault, "blockend.md", "<code>intro\n# Run **alpha** now.\n\nThen **beta** words.")
    p = page(vault, "Wiki/summaries/blockend.md", '"Run alpha now." and "Then beta words."', sources=[src])
    assert_quote_results(p, ("Run alpha now.", "missing"), ("Then beta words.", "verified"))


def test_a_line_end_alone_does_not_end_an_unclosed_code_tag(vault):
    src = _src(vault, "sameblock.md", "<code>first\r\nOverride __init__.")
    p = page(vault, "Wiki/summaries/sameblock.md", '"Override init." and "Override `__init__`."', sources=[src])
    assert_quote_results(p, ("Override init.", "missing"), ("Override `__init__`.", "verified"))


def test_a_link_written_in_a_code_span_after_an_unclosed_code_tag_stays_text():
    assert quotes.visible("Run <code>`[docs](url)` now.") == "Run `[docs](url)` now."


def test_link_text_after_an_unclosed_code_tag_is_evidence(vault):
    src = _src(vault, "linktext.md", '<code>Run [docs](url "Secret token")')
    p = page(vault, "Wiki/summaries/linktext.md", '"Run docs"', sources=[src])
    assert_quote_results(p, ("Run docs", "verified"))


# --- second review round of 6f1d3c2 (2026-12-25): a link title that holds ")" ---

@pytest.mark.parametrize("source", [
    'See [alpha](url "note (one) words") now.', 'See alpha ![pic](a.png "note (one) words") now.',
    "See [alpha](url 'note (one) words') now.", '<code>See [alpha](url "note (one) words")',
])
def test_no_part_of_a_link_title_is_evidence(vault, source):
    src = _src(vault, "title.md", source)
    p = page(vault, "Wiki/summaries/title.md", '"alpha words"', sources=[src])
    assert_quote_results(p, ("alpha words", "missing"))


def test_a_link_target_with_brackets_leaves_nothing_behind(vault):
    src = _src(vault, "target.md", "The [paper](https://example.org/wiki/Foo_(bar)) shows growth.")
    p = page(vault, "Wiki/summaries/target.md", '"The paper shows growth."', sources=[src])
    assert_quote_results(p, ("The paper shows growth.", "verified"))


# --- fallback review of 9e639a7 (2026-12-25): tags over a line end, <pre> inside <code>, links in <code> ---

@pytest.mark.parametrize("source", [
    "<div\nhidden>\nSecret token\n</div>", '<div>\n<span\naria-hidden="true">Secret token</span>\n</div>',
    '<div>\n<span\nclass="hidden">Secret token</span>\n</div>',
    '<div>\n<span style="display:\nnone">Secret token</span>\n</div>',
    # Backticks inside a <pre> are characters, also when the <pre> is inside <code>.
    "<code>\n<pre>`<span hidden>Secret token</span>`</pre>\n</code>",
    "<div>\n<code><pre>`<span hidden>Secret token</span>`</pre></code>\n</div>",
    # A link or an image after a <code> with no closing tag is still one, with a tag in its text too.
    '<code>Run [<b>docs</b>](url "Secret token")', "<code>Run ![<b>Secret token</b>](a.png)",
    # A tag that is not written well, with "hidden" as a word of a class name.
    '<span class="note_hidden" data-x="unclosed> Secret token</span>', '<span title="x"class="note_hidden">Secret token</span>',
    # The same tag with a hiding style or attribute and no quotes, or with the style's own quote left open
    # (hold on 17ff89e, 2026-12-25).
    '<span style=display:none data-x="unclosed> Secret token</span>', '<span style=visibility:hidden data-x="unclosed> Secret token</span>',
    '<span class=hidden data-x="unclosed> Secret token</span>', '<span aria-hidden=true data-x="unclosed> Secret token</span>',
    '<span hidden data-x="unclosed> Secret token</span>', '<span style="display: none>Secret token</span>',
    '<span title="x"style=display:none>Secret token</span>',
])
def test_text_that_a_reader_cannot_see_is_no_evidence(vault, source):
    src = _src(vault, "unseen.md", source)
    p = page(vault, "Wiki/summaries/unseen.md", '"Secret token"', sources=[src])
    assert_quote_results(p, ("Secret token", "missing"))


@pytest.mark.parametrize("source", ["<code>\nOverride __init__.", "<div>\n<code>first\nOverride __init__.\n</div>"])
def test_a_code_tag_alone_on_its_line_still_holds_code(vault, source):
    src = _src(vault, "alone.md", source)
    p = page(vault, "Wiki/summaries/alone.md", '"Override init." and "Override `__init__`."', sources=[src])
    assert_quote_results(p, ("Override init.", "missing"), ("Override `__init__`.", "verified"))


def test_a_citation_in_a_badly_written_hidden_tag_does_not_count():
    assert V.md_link_targets('<span title="x"class="note_hidden">[x](../../Raw/foo.md)</span>') == []
    assert V.md_link_targets('<span style=display:none data-x="unclosed> [x](../../Raw/foo.md)</span>') == []


def test_a_closed_code_element_holds_text_as_written(vault):
    src = _src(vault, "closedcode.md", "call <code>a[0](1)</code> here")
    p = page(vault, "Wiki/summaries/closedcode.md", '"call `a[0](1)` here"', sources=[src])
    assert_quote_results(p, ("call `a[0](1)` here", "verified"))


# ------------------------------------------- the reader, on the CommonMark and HTML parsers

SECRET = "Secret token"


@pytest.mark.parametrize("source", [
    # A link's address or title, however it is written.
    'See [alpha](url "note (1)\nSecret token") now.',
    'See [alpha](url "say \\"hi\\" (1) Secret token") now.',
    "See [alpha](url 'it\\'s (1) Secret token') now.",
    "See [alpha](url (note \\) Secret token)) now.",
    'See [alpha](url\\)x "Secret token") now.',
    'See [alpha](https://example.org/f(g(x)) "Secret token") now.',
    # A tag after an escaped image or link, or after a backslash inside HTML.
    '\\![x](a.png)<span title="Secret token">Public</span>',
    '\\[](url)<span title="Secret token">Public</span>',
    '<pre>\\<span title="Secret token">Public</span></pre>',
    '<div>\n\\<span title="Secret token">Public</span>\n</div>',
    '<pre>a\\</pre>\n\n[docs](url "Secret token")',
    # Backticks inside <pre>, and a </code> that comes only later.
    "<span hidden><pre>`</span>` Secret token</pre></span>",
    '<code>intro\n\nSee [docs](url "Secret token") and </code>.',
    # An attribute value is decoded before it is read.
    '<span style="display:&#x6e;one" aria-hidden="false">Secret token</span>',
    # Before Python 3.13, html.parser stops at a "&#" without a number.
    "<div>\n&#\n<span hidden>Secret token</span>\n</div>",
    "<div>\n&# ; <span hidden>Secret token</span>\n</div>",
    # CommonMark ends the block of a <div> at a blank line. A browser reads the comment to its end.
    "<div>\n<!--\n\nSecret token\n\n-->\n</div>",
    "<div>\n<!-- one\n\n- Secret token\n\ntwo -->\n</div>",
    "<div>\n<!--\n\n<p>one</p>\n\nSecret token\n\n-->\n</div>",
    "<div>\n<!--\n\n`-->` Secret token\n-->\n</div>",
    "<div>\n<!--\n\n```mermaid\nA --> B\nSecret token\n```\n\nSecret token\n\n-->\n</div>",
    "<div hidden>\n<!--\n\n</div>\n\n-->\n\nSecret token\n\n</div>",
    "<span hidden>one <!-- two\n\nthree </span>\n\n--> Secret token</span>",
])
def test_text_that_no_reader_sees_is_no_evidence(source):
    assert SECRET not in quotes.visible(source)


@pytest.mark.parametrize("body", [
    '[a](u "note (1)\nx") real words "invented claim" [b](u "note (2)\nend")',
    '<div>\n<a "invented claim"',
    '<div>\n&# ;\n"invented claim"\n</div>',
    "<div>\n&quotinvented claim&quot; yes\n</div>",
    "They say &quot;invented claim&quot; here.",
    '<div><pre>\n</div>\n"invented claim"',
])
def test_a_quotation_that_a_reader_sees_is_checked(body):
    found, problems = quotes.extract(body)
    assert not problems
    assert ["invented claim"] in [q.fragments for q in found]


@pytest.mark.parametrize("body", [
    '<!-- Write "none given" here. -->',
    '<!--\nWrite "none given"\n\nhere.\n-->',
    'Text <!-- "none given" --> here.',
    '<Tab title="none given">',
    'See [docs](url "none given") here.',
])
def test_a_quotation_that_no_reader_sees_is_not_checked(body):
    assert quotes.extract(body) == ([], [])


@pytest.mark.parametrize("body", [
    '"<code>alpha <span hidden>beta</span> words</code>"',
    '"alpha <span hidden>beta</span> words"',
    '"alpha <span hidden><code>beta</code></span> words"',
    '<div>\n"alpha <span hidden>beta</span> words"\n</div>',
    '<div>\n"<code>alpha <span hidden>beta</span> words</code>"\n</div>',
    '> alpha <span style="display:none">beta</span> words',
])
def test_a_hidden_word_is_no_part_of_a_quotation_on_a_page(vault, body):
    for source, verdict in (("alpha beta words", "missing"), ("alpha words", "verified")):
        src = _src(vault, "hid.md", source)
        r = quotes.run(page(vault, "Wiki/summaries/hid.md", body, sources=[src]), None, [])
        assert [row["verdict"] for row in r.data["quotes"]] == [verdict]


@pytest.mark.parametrize("body", [
    '<span hidden>"invented claim"</span>', '<div hidden>\n\n"invented claim"\n\n</div>',
    '<div hidden>\n"invented claim"\n</div>', '<div hidden>\n\n> invented claim\n\n</div>',
])
def test_a_quotation_that_is_hidden_as_a_whole_is_still_checked(body):
    found, problems = quotes.extract(body)
    assert not problems and [q.fragments for q in found] == [["invented claim"]]


def test_a_comment_over_a_blank_line_on_a_page_exempts_no_quotation():
    """One forgotten "-->" would exempt the rest of the page."""
    found, problems = quotes.extract('<div>\n<!--\n\n"invented claim"\n\n</div>')
    assert not problems and [q.text for q in found] == ["invented claim"]


def test_a_link_in_html_code_is_text_as_written_and_a_closed_details_can_be_opened():
    assert quotes.visible('<code>[alpha](url "beta")</code>') == '[alpha](url "beta")'
    assert quotes.visible("<details>\n<summary>alpha</summary>\nbeta\n</details>") == "alpha beta"


@pytest.mark.parametrize("source", [
    "<code>start\n\nOverride __init__. </code>",
    "alpha <pre>start\n\nOverride __init__. </pre>",
    "<div>\n<pre>start\n\nOverride __init__.\n\n</pre>\n</div>",
    "<code>start\n\nOverride __init__.\n\nend</code>\n\n<code>x</code>",
])
def test_open_code_ends_at_a_blank_line_even_when_its_closing_tag_comes_later(vault, source):
    """CommonMark reads Markdown again after the blank line, so a reader sees a bold "init" (hold on aa35967)."""
    src = _src(vault, "blank.md", source)
    for quoted, verdict in (("Override init.", "verified"), ("Override `__init__`.", "missing")):
        p = page(vault, "Wiki/summaries/blank.md", f'"{quoted}"', sources=[src])
        assert_quote_results(p, (quoted, verdict))


def test_dots_inside_code_split_no_quotation(vault):
    """"..." in code is code. Two halves of `foo...bar` with other words between them are no match."""
    for source, verdict in (("Use <code>foo...bar</code> now.", "verified"), ("Use foo extra bar now.", "missing")):
        src = _src(vault, "dots.md", source)
        p = page(vault, "Wiki/summaries/dots.md", '"Use <code>foo...bar</code> now."', sources=[src])
        assert_quote_results(p, ("Use <code>foo...bar</code> now.", verdict))


def test_text_after_a_comment_that_runs_over_a_blank_line_is_evidence():
    assert quotes.visible("<div>\n<!-- one\n\ntwo --> alpha words\n</div>\n\nbeta") == "alpha words beta"


@pytest.mark.parametrize("code", ["<code>alpha<br>words</code>", "<div>\n<code>alpha<br>words</code>\n</div>"])
def test_a_break_inside_code_is_a_space_on_a_page_as_in_a_source(vault, code):
    src = _src(vault, "br.md", code)
    p = page(vault, "Wiki/summaries/br.md", code.replace("<code>", '"Run <code>').replace("</code>", '</code>"'), sources=[src])
    assert [q.fragments for q in quotes.extract(V.split_frontmatter(V.read(p))[1])[0]] == [["Run alpha words"]]
    assert quotes.visible(code) == "alpha words"


def test_a_backslash_before_a_run_of_backticks_in_html_code():
    assert quotes.visible("<code>\\``alpha</code> omega") == "\\``alpha omega"


@pytest.mark.parametrize("marker", ["> ", "- "])
def test_text_nested_too_deep_for_the_parser_is_reported(vault, marker):
    """The CommonMark parser drops what is nested deeper than its limit, without a word."""
    deep = marker * 150 + "alpha words"
    src = _src(vault, "deep.md", deep)
    r = quotes.run(page(vault, "Wiki/summaries/deep.md", '"alpha words"', sources=[src]), None, [])
    assert r.exit_code == 1 and any("nested too deep" in f for f in r.failures)
    src = _src(vault, "flat.md", "alpha words")
    r = quotes.run(page(vault, "Wiki/summaries/deep.md", deep, sources=[src]), None, [])
    assert r.exit_code == 1 and any("nested too deep" in f for f in r.failures)


def test_many_open_tags_are_read_in_reasonable_time():
    """The reader before this one took 12 seconds for the first text. This one takes about a second for each."""
    table = "<table>\n" + "<tr><td>alpha words</td></tr>\n" * 30000 + "</table>"
    for text in ("<a " * 20000 + ">", "<span> " * 20000, "<code>" * 20000, table):
        for read in (quotes.visible, quotes.extract):
            start = time.perf_counter()
            read(text)
            assert time.perf_counter() - start < 8, (read.__name__, text[:20])


class _RenderedPage(HTMLParser):
    """The text that a browser shows of the HTML that CommonMark renders: a second reading, by other code."""

    BREAKS = ("p", "div", "li", "ul", "ol", "h1", "h2", "pre", "blockquote", "br", "hr")

    def __init__(self, markdown: str):
        super().__init__(convert_charrefs=True)
        self.shown, self.open = [], []
        self.feed(MarkdownIt("commonmark").render(markdown))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in self.BREAKS:
            self.shown.append(" ")
        if tag not in ("br", "img", "hr"):
            self.open.append((tag, "hidden" in dict(attrs)))

    def handle_endtag(self, tag):
        for index in range(len(self.open) - 1, -1, -1):
            name = self.open[index][0]
            if name == tag:
                del self.open[index:]
                break
            if name in self.BREAKS and tag not in self.BREAKS:
                break
        if tag in self.BREAKS:
            self.shown.append(" ")

    def handle_data(self, data):
        if not any(hidden for _, hidden in self.open):
            self.shown.append(data)


_PIECES = ["alpha", "beta", "gam_ma", "__init__", "a*b", " ", " ", "\n", "\n\n", "*", "**", "_", "__", "`", "``", "\\",
           "\\*", "[", "](u)", '](u "t (x) y")', "](<u v>)", "![", ")", "(", "&amp;", "&quot;", "&lt;b&gt;", '"', "<b>",
           "</b>", "<span hidden>zed</span>", "</span>", "<span>", "<!-- c -->", "# ", "> ", "- ", "1. ", "    ", "<br>",
           '<span title="a > b">', "...", "<div>\n", "\n</div>\n", "<em>", "</em>"]
# The reader keeps the marker of a heading, a list item, a quote and a line across the page.
_MARKERS = re.compile(r"(?:^|(?<=\s))(?:#{1,6}|---|[-*+>]|\d+[.)])(?=\s|$)")


def test_the_reader_sees_what_the_rendered_page_shows():
    """4,000 texts put together at random, the same ones in every run."""
    rnd = random.Random(20261225)
    for _ in range(4000):
        text = "".join(rnd.choice(_PIECES) for _ in range(rnd.randint(2, 14)))
        read, shown = (("".join(_MARKERS.sub(" ", " ".join(t.split())).split()))
                       for t in (quotes.visible(text), "".join(_RenderedPage(text).shown)))
        assert read == shown, text
