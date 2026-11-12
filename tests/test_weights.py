"""The prompt weighting parser (caster/weights.py). Pure text: no tokenizer, no GPU."""
import pytest

from caster import styles, weights


def span_text(p, start_end_weight):
    s, e, w = start_end_weight
    return p.plain[s:e], w


def test_explicit_weight():
    p = weights.parse("a (rusty iron:1.3) barrel")
    assert p.plain == "a rusty iron barrel"
    assert [span_text(p, s) for s in p.spans] == [("rusty iron", 1.3)]


def test_word_signs():
    p = weights.parse("a rusty++ barrel, oak-")
    assert p.plain == "a rusty barrel, oak"
    assert [span_text(p, s) for s in p.spans] == [("rusty", pytest.approx(1.21)), ("oak", pytest.approx(0.9))]


def test_group_signs():
    p = weights.parse("a (rusty iron)++ barrel")
    assert p.plain == "a rusty iron barrel"
    assert [span_text(p, s) for s in p.spans] == [("rusty iron", pytest.approx(1.21))]


def test_combined_and_nested_weights_multiply():
    p = weights.parse("(rusty:1.3)++ barrel")
    assert [span_text(p, s) for s in p.spans] == [("rusty", pytest.approx(1.3 * 1.21))]
    p = weights.parse("((rusty)+ iron)++ barrel")
    assert p.plain == "rusty iron barrel"
    assert [span_text(p, s) for s in p.spans] == [("rusty", pytest.approx(1.1 * 1.21)), (" iron", pytest.approx(1.21))]


@pytest.mark.parametrize("text", ["a two-handed sword", "a sci-fi crate", "a sword (two-handed)", "rusty+x",
                                  "(rusty+)", "a - b", "(:1.3)", "(no close", "no open)", "((a)"])
def test_plain_text_stays_plain(text):
    p = weights.parse(text)
    assert p.plain == text and p.spans == [] and not p.clamped


@pytest.mark.parametrize("text, word", [("rusty+, barrel", "rusty"), ("rusty+. barrel", "rusty"), ("a rusty+", "rusty")])
def test_signs_count_before_every_boundary(text, word):
    p = weights.parse(text)
    assert [p.plain[s:e] for s, e, _ in p.spans] == [word]


def test_weights_are_clamped_to_0_2():
    p = weights.parse("(rusty:3) (oak:1.5)")
    assert p.clamped
    assert [span_text(p, s) for s in p.spans] == [("rusty", 2.0), ("oak", 1.5)]
    assert not weights.parse("(rusty:2)").clamped


def test_source_maps_back_to_the_original_text():
    text = "a (rusty:1.3)++ barrel"
    p = weights.parse(text)
    assert "".join(text[i] for i in p.source) == p.plain
    assert text[p.source[p.plain.index("barrel")]:].startswith("barrel")


def test_unweighted_keeps_everything():
    p = weights.unweighted("a (rusty:1.3) barrel+")
    assert p.plain == "a (rusty:1.3) barrel+" and p.spans == [] and set(p.weights) == {1.0}


def test_no_style_or_framing_text_reads_as_weighting():
    data = styles.load()
    for s in data["styles"]:
        full = styles.full_prompt("x", s["id"], data)
        p = weights.parse(full)
        assert p.plain == full and p.spans == [], s["id"]
