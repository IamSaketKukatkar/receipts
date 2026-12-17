from receipts.claims import classify, extract_claims, split_sentences


def test_sentence_split_keeps_offsets_and_respects_abbreviations():
    text = "Dr. Smith measured 3.5 kg in the U.S. lab. It was confirmed by J. R. R. Tolkien. Done?"
    sentences = split_sentences(text)
    assert [s.text for s in sentences] == [
        "Dr. Smith measured 3.5 kg in the U.S. lab.",
        "It was confirmed by J. R. R. Tolkien.",
        "Done?",
    ]
    for s in sentences:
        assert text[s.start : s.end] == s.text


def test_list_items_are_separate_sentences():
    text = "Facts:\n- Paris is the capital of France\n- Berlin is the capital of Germany"
    texts = [s.text for s in split_sentences(text)]
    assert "Paris is the capital of France" in texts
    assert "Berlin is the capital of Germany" in texts


def test_opinions_hedges_questions_and_framing_are_skipped():
    assert classify("It is arguably the most important telescope ever built.") == "Hedged statement"
    assert classify("You should definitely visit the Himalayas at least once.") == "Opinion or advice"
    assert classify("When was the Eiffel Tower built in Paris?") == "Question"
    assert classify("Here's a quick overview of the early space race.") == "Framing, not a claim"
    assert classify("The Hubble Space Telescope was launched in 1990.") is None


def test_compound_sentences_split_into_atomic_claims():
    text = "Apollo 11 landed on the Moon in 1969, and Neil Armstrong became the first person to walk on it."
    claims, _ = extract_claims(text)
    assert [c.text for c in claims] == [
        "Apollo 11 landed on the Moon in 1969",
        "Neil Armstrong became the first person to walk on it.",
    ]
    for c in claims:
        assert text[c.span.start : c.span.end] == c.text


def test_pronoun_claims_inherit_the_subject():
    claims, _ = extract_claims("Mount Everest is the highest mountain on Earth. Its elevation is 8,849 metres.")
    assert claims[1].text == "Its elevation is 8,849 metres."
    assert claims[1].subject == "Mount Everest"


def test_pronoun_in_second_clause_takes_nearest_antecedent():
    claims, _ = extract_claims("Google released BERT in 2018, and it quickly became a standard baseline for NLP.")
    assert claims[1].subject == "BERT"


def test_skipped_sentences_report_a_reason():
    claims, skipped = extract_claims("Sure! The Nile flows into the Mediterranean Sea. I think it is beautiful.")
    assert len(claims) == 1
    assert {s.reason for s in skipped} == {"Too short to check", "Hedged statement"}
