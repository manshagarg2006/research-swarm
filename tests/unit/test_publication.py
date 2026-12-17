import pytest

from research_swarm.search.publication import classify_pub_type, reconstruct_abstract


def test_reconstruct_openalex_abstract():
    inv = {"AI": [0, 4], "pricing": [1], "is": [2], "sustainable": [3], "when": [5]}
    assert reconstruct_abstract(inv) == "AI pricing is sustainable AI when"
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


@pytest.mark.parametrize("kwargs,expected", [
    ({"title": "A systematic review and meta-analysis of AI pricing"}, "meta_analysis"),
    ({"title": "AI adoption: a systematic review"}, "systematic_review"),
    ({"title": "Some paper", "raw_type": "posted-content"}, "preprint"),
    ({"title": "Some paper", "source_hint": "arxiv"}, "preprint"),
    ({"title": "Retracted: AI and margins", "raw_type": "journal-article"}, "retraction"),
    ({"title": "Generative AI pricing models", "raw_type": "journal-article", "venue": "J. Bus. Res."}, "peer_reviewed"),
    ({"title": "Generative AI pricing models", "raw_type": "journal-article"}, "other"),
    ({"title": "Commentary: the AI bubble"}, "opinion"),
    ({"title": "AI and jobs", "venue": "NBER Working Paper Series"}, "working_paper"),
    ({"title": "Proceedings paper", "raw_type": "proceedings-article"}, "conference_paper"),
    ({"title": "Annual digital economy report", "raw_type": "report"}, "technical_report"),
])
def test_publication_type_classification(kwargs, expected):
    assert classify_pub_type(**kwargs) == expected
