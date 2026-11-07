from src.data import fmt_number, parse_number


def final(text):
    return parse_number(text, final_answer=True)


def test_dollars_and_commas():
    assert final("So it costs this much.\nFinal answer: $1,200") == 1200


def test_lowercase_decimal():
    assert final("final answer: 1200.0") == 1200


def test_units_after_number():
    assert final("Final Answer: 12 apples") == 12


def test_fraction():
    assert final("Final answer: 3/4") == 0.75


def test_markdown_bold():
    assert final("**Final answer:** 42") == 42


def test_no_marker():
    assert final("I think it's 18 now?") is None


def test_two_markers_takes_last():
    assert final("Final answer: 4\nWait, no.\nFinal answer: 10") == 10


def test_negative():
    assert final("Final answer: -3") == -3


def test_any_number_mathdial_ending():
    assert parse_number("...so 15-5=10 spoons.\n 10") == 10
    assert parse_number("128.") == 128
    assert parse_number("no numbers") is None


def test_fmt_number():
    assert fmt_number(10.0) == "10" and fmt_number(2.5) == "2.5"
