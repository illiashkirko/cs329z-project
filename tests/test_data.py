from src.data import build_scenario

ROW = {
    "qid": 6000025,
    "question": "Julia bought spoons ... How many spoons were in Julia's package?",
    "ground_truth": "The total was 12+3=15 spoons.\nSo Julia's package had 15-5=10 spoons.\n 10",
    "student_incorrect_solution": "Let x be the spoons.\nx + 5 = 9\nx = 4\n 4",
    "student_profile": "Mariana is a 7th grade student.",
    "teacher_described_confusion": "subtracting instead of adding",
    "conversation": "Teacher: SECRET TEACHER TURNS",
}


def test_build_scenario():
    scn = build_scenario(ROW)
    assert scn["answer"] == 10 and scn["wrong_answer"] == 4
    assert scn["answer_text"].endswith("15-5=10 spoons.")  # bare-number line stripped
    assert scn["incorrect_solution"].endswith("x = 4")
    assert "SECRET" not in str(scn)  # teacher dialogue never enters a scenario


def test_drops_when_wrong_equals_right():
    row = dict(ROW, student_incorrect_solution="... 10\n 10")
    assert build_scenario(row) is None
