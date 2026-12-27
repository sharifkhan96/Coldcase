import pytest
from subject_textwrap import dedent, fill, indent, shorten, wrap

TEXT = "The quick brown fox jumps over the lazy dog."


def test_wrap():
    assert wrap(TEXT, 20) == ["The quick brown fox", "jumps over the lazy", "dog."]


def test_fill():
    assert fill("aaa bbb ccc", width=7) == "aaa bbb\nccc"


def test_long_word():
    assert wrap("abcdefghij", 4) == ["abcd", "efgh", "ij"]


def test_keep_long_word():
    assert wrap("abcdefghij kl", 4, break_long_words=False) == ["abcdefghij", "kl"]


def test_indents():
    out = wrap(TEXT, 24, initial_indent="* ", subsequent_indent="  ")
    assert out[0].startswith("* ") and out[1].startswith("  ")


def test_shorten():
    assert shorten("Hello  world!", width=12) == "Hello world!"
    assert shorten("Hello  world!", width=11) == "Hello [...]"


def test_max_lines():
    assert len(wrap(TEXT, 20, max_lines=2)) == 2


def test_bad_width():
    with pytest.raises(ValueError):
        wrap("x", 0)


def test_dedent_and_indent():
    assert dedent("  a\n    b\n") == "a\n  b\n"
    assert indent("a\n\nb\n", "> ") == "> a\n\n> b\n"


def test_sentence_endings():
    assert fill("One. Two.", fix_sentence_endings=True) == "One.  Two."
