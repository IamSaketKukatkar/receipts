from receipts.text import content_terms, entities, measures, quantities, similarity, years


def test_years_and_measures_are_separated():
    assert years("Apollo 11 landed on July 20, 1969.") == {1969}
    m = measures("Its elevation is 8,849 metres.")
    assert [(q.value, q.unit) for q in m] == [(8849.0, "metres")]


def test_decimal_with_thousands_separator():
    (q,) = [q for q in quantities("measured as 8,848.86 m") if not q.is_year]
    assert q.value == 8848.86
    assert q.unit == "m"


def test_numbers_inside_names_are_ignored():
    assert quantities("Apollo 11 and Sputnik 1 were missions") == []


def test_unknown_words_are_not_units():
    (q,) = quantities("it had 3 landed modules")
    assert q.unit is None


def test_entities_strip_leading_function_words_and_possessives():
    ents = entities("The Soviet Union launched Sputnik 1 from Earth's orbit.")
    assert "Soviet Union" in ents
    assert "Sputnik 1" in ents
    assert "Earth" in ents


def test_content_terms_drop_stopwords_and_stem():
    assert content_terms("The towers were completed") == {"tower", "complet"}


def test_title_similarity_is_order_aware():
    assert similarity("Attention is all you need", "Attention Is All You Need") == 1.0
    assert similarity("Attention Is All You Need", "Is Attention All You Need?") < 0.9
    assert similarity("Deep learning", "Quantum chromodynamics on the lattice") < 0.4
