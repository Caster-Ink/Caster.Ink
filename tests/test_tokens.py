"""The prompt chunking and counter. Uses the concept model's real tokenizer files, on the CPU. Counts leave out the
start and end markers: each chunk holds 75 tokens, and up to 3 chunks (225 tokens) are used."""
import pytest
from fastapi.testclient import TestClient

from caster import tokens
from caster.api import create_app

CAT = "cat "  # one token, and 4 characters, so positions are easy to work out


def cats(n):
    return (CAT * n).rstrip()


# ---- the tokenizer ----------------------------------------------------------------------------------------------
def test_fast_tokenizer_matches_the_slow_one():
    from transformers import CLIPTokenizer
    slow = CLIPTokenizer.from_pretrained(str(tokens.tokenizer_dir()), local_files_only=True)
    fast = tokens._load()
    for text in ["a cat", "a weathered oak barrel, bound with blackened iron hoops.", "Two-handed sci-fi C++ (rusty)", ""]:
        assert fast(text, add_special_tokens=False).input_ids == slow(text, add_special_tokens=False).input_ids


def test_comma_is_one_token():
    assert tokens.comma_id() == 267


# ---- splitting -----------------------------------------------------------------------------------------------------
def lengths(text):
    return [len(c) for c in tokens.prepare(text)["chunks"]]


def test_short_prompt_is_one_chunk():
    r = tokens.count("a cat")
    assert r["tokens"] == 2 and r["chunks"] == 1 and r["over"] is False and r["dropped"] == ""
    assert r["ranges"] == [[0, 5]] and r["cut_at"] is None


def test_75_tokens_is_one_chunk_and_76_is_two():
    assert lengths(cats(75)) == [75]
    assert lengths(cats(76)) == [75, 1]
    r = tokens.count(cats(76))
    assert r["chunks"] == 2 and not r["over"] and r["ranges"] == [[0, 300], [300, 303]]


def test_with_no_comma_the_split_is_at_75():
    assert lengths(cats(80)) == [75, 5]


def test_a_comma_in_the_lookback_ends_the_chunk_after_it():
    # 70 cats, a comma (token 71), then 10 dogs: the comma is in the last 20 tokens of the first window
    assert lengths(cats(70) + ", " + " ".join(["dog"] * 10)) == [71, 10]


def test_a_comma_before_the_lookback_is_ignored():
    # comma is token 51, before the last 20 tokens of the window (56-75)
    assert lengths(cats(50) + ", " + " ".join(["dog"] * 30)) == [75, 6]


def test_no_back_up_when_nothing_follows():
    assert lengths(cats(74) + ",") == [75]


def test_past_225_tokens_is_cut_off():
    r = tokens.count(cats(230))
    assert r["tokens"] == 230 and r["chunks"] == 3 and r["over"] is True
    assert r["dropped"] == cats(5) and r["cut_at"] == 225 * 4


def test_empty_prompt_is_one_empty_chunk():
    assert tokens.prepare("")["chunks"] == [[]]


# ---- weighting -----------------------------------------------------------------------------------------------------
def test_token_weights_line_up_with_their_words():
    p = tokens.prepare("a (rusty:1.5) barrel", weighting=True)
    assert p["weights"] == [[1.0, 1.5, 1.0]]


def test_with_the_switch_off_operators_are_plain_text():
    assert tokens.count("(rusty:1.5)")["tokens"] > tokens.count("(rusty:1.5)", weighting=True)["tokens"]
    assert set(sum(tokens.prepare("(rusty:1.5)")["weights"], [])) == {1.0}


def test_clamped_weights_are_reported():
    assert tokens.count("(rusty:3)", weighting=True)["clamped"] is True
    assert tokens.count("(rusty:3)")["clamped"] is False


def test_chunk_edges_include_removed_operators():
    text = CAT * 75 + "(dog:1.2) bird"
    r = tokens.count(text, weighting=True)
    assert r["ranges"][1] == [300, len(text)]  # starts at the "(", not at "dog"


# ---- ranges and framing, through the service (style and framing text included) ---------------------------------
def check_ranges(typed, r):
    edges = [g for g in r["ranges"] if g]
    for a, b in edges:
        assert 0 <= a < b <= len(typed)
    for (_, b), (a, _) in zip(edges, edges[1:]):
        assert b <= a  # no overlaps


def test_leading_spaces_are_kept_in_the_ranges(make_service):
    svc = make_service(start=False)
    typed = "   " + cats(90)
    r = svc.prompt_tokens(typed, "freeform")
    check_ranges(typed, r)
    start = r["ranges"][1][0]
    assert typed[start:].startswith("cat") and typed[start - 1] == " "


def test_a_chunk_outside_the_typed_text_has_no_range():
    parts = {"user_start": 0, "user_len": 40, "user_shift": 0, "framing_start": None}
    r = tokens.count(cats(80), parts=parts)
    assert r["ranges"][0] == [0, 40] and r["ranges"][1] is None


def test_framing_stays_in_chunk_1_for_a_short_prompt(make_service):
    r = make_service(start=False).prompt_tokens("a cat", "freeform")
    assert r["framing"] == {"first": 1, "last": 1, "cut": False}


def test_long_prompt_moves_the_framing_to_chunk_2(make_service):
    r = make_service(start=False).prompt_tokens(cats(75), "freeform")
    assert r["framing"] == {"first": 2, "last": 2, "cut": False}


def test_framing_split_across_a_boundary(make_service):
    r = make_service(start=False).prompt_tokens(cats(50), "freeform")
    assert r["framing"]["first"] == 1 and r["framing"]["last"] == 2


def test_framing_cut_off_past_the_cap(make_service):
    r = make_service(start=False).prompt_tokens(cats(220), "freeform")
    assert r["over"] and r["framing"]["cut"] is True and r["cut_at"] is None  # the typed text all fits


# ---- the API -------------------------------------------------------------------------------------------------------
def test_api_counts_style_and_framing_text(make_service):
    c = TestClient(create_app(make_service(start=False)))
    freeform = c.post("/api/tokens", json={"prompt": "a cat", "style": "freeform"}).json()
    dark = c.post("/api/tokens", json={"prompt": "a cat", "style": "dark_fantasy"}).json()
    assert 20 < freeform["tokens"] < dark["tokens"] <= 75


def test_api_reads_weighting_only_when_asked(make_service):
    c = TestClient(create_app(make_service(start=False)))
    off = c.post("/api/tokens", json={"prompt": "(cat:1.5)", "style": "freeform"}).json()
    on = c.post("/api/tokens", json={"prompt": "(cat:1.5)", "style": "freeform", "weighting": True}).json()
    assert on["tokens"] < off["tokens"]


def test_api_rejects_an_unknown_style(make_service):
    svc = make_service(start=False)
    assert TestClient(create_app(svc)).post("/api/tokens", json={"prompt": "a cat", "style": "nonsense"}).status_code in (400, 404)


def test_batch_counts_each_line_with_box_line_numbers(make_service):
    c = TestClient(create_app(make_service(start=False)))
    r = c.post("/api/tokens/batch", json={"text": "a cat\n\n   \r\na dog\r\n", "style": "freeform"}).json()
    assert [line["line"] for line in r["lines"]] == [1, 4]
    single = c.post("/api/tokens", json={"prompt": "a dog", "style": "freeform"}).json()
    assert r["lines"][1]["tokens"] == single["tokens"]


def test_batch_applies_style_and_weighting_to_every_line(make_service):
    c = TestClient(create_app(make_service(start=False)))
    body = {"text": "(cat:1.5)\n(dog:1.5)", "style": "dark_fantasy"}
    off = c.post("/api/tokens/batch", json=body).json()["lines"]
    on = c.post("/api/tokens/batch", json={**body, "weighting": True}).json()["lines"]
    assert all(a["tokens"] > b["tokens"] for a, b in zip(off, on))
    short = c.post("/api/tokens/batch", json={**body, "style": "freeform"}).json()["lines"]
    assert all(a["tokens"] > b["tokens"] for a, b in zip(off, short))


@pytest.mark.parametrize("text", ["a cat", ""])
def test_batch_rejects_an_unknown_style(make_service, text):
    c = TestClient(create_app(make_service(start=False)))
    assert c.post("/api/tokens/batch", json={"text": text, "style": "nonsense"}).status_code in (400, 404)
