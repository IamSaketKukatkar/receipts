"""Built-in example inputs. Their source lookups are recorded in
``fixtures/demo_http.json.gz`` so the demo runs without internet access."""

from __future__ import annotations

EXAMPLES: list[dict[str, str]] = [
    {
        "id": "space-race",
        "title": "Space race overview",
        "blurb": "A confident chatbot answer with one wrong date and an invented paper.",
        "text": (
            "Sure! Here's a quick overview of the early space race.\n\n"
            "The Soviet Union launched Sputnik 1, the first artificial satellite, in 1957. "
            "Yuri Gagarin became the first human in space in 1961. "
            "Apollo 11 landed on the Moon in 1968, and Neil Armstrong became the first person to walk on the Moon. "
            "The Hubble Space Telescope was launched in 1990. "
            "It is arguably the most important telescope ever built.\n\n"
            "Space debris has been a concern since the 1970s. Kessler and Cour-Palais (1978), "
            '"Collision frequency of artificial satellites: The creation of a debris belt", '
            "first described the runaway collision scenario. A later analysis by Hartmann & Okafor (2019), "
            '"Orbital debris cascades after the Apollo era: a quantitative reassessment", '
            "doi:10.9999/jsps.2019.0412, estimated that cascades could begin within a decade."
        ),
    },
    {
        "id": "ml-history",
        "title": "Deep learning history",
        "blurb": "Mostly right, but one citation has the wrong year.",
        "text": (
            "Modern language models are built on the Transformer architecture, introduced by "
            'Vaswani et al. (2017), "Attention Is All You Need". '
            "Google released BERT in 2018, and it quickly became a standard baseline for language understanding. "
            "The original paper is Devlin et al. (2016), "
            '"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding".\n\n'
            "Geoffrey Hinton, Yoshua Bengio and Yann LeCun received the 2018 Turing Award "
            "for their work on deep learning. "
            "Their joint review, LeCun, Bengio & Hinton (2015), appeared in Nature: doi:10.1038/nature14539. "
            "I think this is the best introduction to the field."
        ),
    },
    {
        "id": "geography",
        "title": "Mountains and rivers",
        "blurb": "A clean answer. Expect mostly green.",
        "text": (
            "Mount Everest is Earth's highest mountain above sea level, located in the Himalayas. "
            "Its elevation is 8,849 metres. "
            "Edmund Hillary and Tenzing Norgay made the first confirmed ascent of Mount Everest in 1953. "
            "The Nile is a major river in northeastern Africa that flows into the Mediterranean Sea. "
            "You should definitely visit the Himalayas at least once."
        ),
    },
]


def get_example(example_id: str) -> dict[str, str] | None:
    return next((e for e in EXAMPLES if e["id"] == example_id), None)
