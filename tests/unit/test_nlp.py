import pytest

from research_swarm.intelligence import nlp


@pytest.mark.parametrize("text,label", [
    ("Compute costs rose sharply, reducing margins.", "critical"),
    ("Costs declined by 80%, improving unit economics.", "supportive"),
    ("Usage-based pricing increased gross margins by 18%.", "supportive"),
    ("Usage-based pricing did not increase gross margins.", "critical"),
    ("Churn increased among enterprise users.", "critical"),
    ("Revenue fell 20% while costs rose.", "critical"),
    ("Several startups shut down after failing to reach profitability.", "critical"),
    ("Open-source models reduce licensing costs, which benefits startups.", "supportive"),
    ("The intervention had no significant effect on revenue.", "critical"),
    ("The report was published in March.", "neutral"),
])
def test_polarity(text, label):
    assert nlp.polarity(text)[0] == label


def test_number_normalisation():
    nums = nlp.extract_numbers("The market reached $45 billion in 2024, up 18% with 1,200 firms and a 3x multiple.")
    by_kind = {n["kind"]: n for n in nums}
    assert by_kind["currency"]["normalized"] == pytest.approx(45e9)
    assert by_kind["currency"]["unit"] == "USD"
    assert by_kind["percent"]["value"] == 18
    assert by_kind["multiple"]["value"] == 3
    assert all(n["value"] != 2024 for n in nums), "bare years are not metrics"


def test_rupee_and_crore():
    nums = nlp.extract_numbers("Revenue was ₹500 crore last year.")
    assert nums and nums[0]["unit"] == "INR" and nums[0]["normalized"] == pytest.approx(500 * 1e7)


def test_sentence_splitter_handles_abbreviations_and_decimals():
    s = nlp.split_sentences("Dr. Smith found growth of 3.5% in the U.S. economy. Revenue rose. See Fig. 2 for details.")
    assert s == ["Dr. Smith found growth of 3.5% in the U.S. economy.", "Revenue rose.", "See Fig. 2 for details."]


def test_study_design_sample_geography_hedges_forecast():
    assert nlp.study_design("a randomized controlled trial of 400 enterprises") == "randomized_controlled_trial"
    assert nlp.sample_size("a survey of 1,200 firms") == (1200, "firms")
    assert nlp.geographies("startups in India and Southeast Asia") == ["India", "Southeast Asia"]
    assert nlp.hedges("This may suggest growth")
    assert not nlp.hedges("Revenue grew 10% in 2024.")
    assert nlp.forecast_year("The market is expected to reach $1 trillion by 2030.") == 2030
    assert nlp.time_period("between 2021 and 2023") == "2021-2023"


import pytest  # noqa: E402


@pytest.mark.parametrize("raw,expected", [
    ("CONCLUSION This systematic review evaluates AI adoption across 105 studies.", "This systematic review evaluates AI adoption across 105 studies."),
    ("3.2.3 Machine Learning for Predictive Governance Modeling To predict challenges, SVM models are employed.",
     "To predict challenges, SVM models are employed."),
    ("GOVERNANCE AND THREAT-INTELLIGENCE INTEGRATION Implement formal governance processes.", "Implement formal governance processes."),
    ("2.5 billion users adopted AI assistants in 2024.", "2.5 billion users adopted AI assistants in 2024."),
    ("OECD Countries increased AI investment by 20%.", "OECD Countries increased AI investment by 20%."),
    ("NASA reported that AI tools cut costs.", "NASA reported that AI tools cut costs."),
    ("3. Results show that subscription models had 18% margins.", "Results show that subscription models had 18% margins."),
])
def test_strip_heading_prefix(raw, expected):
    from research_swarm.intelligence import nlp

    assert nlp.strip_heading_prefix(raw) == expected


@pytest.mark.parametrize("text,kind", [
    ("The search strategy was developed using Boolean operators (AND, OR, NOT).", "methodology"),
    ("This systematic review consolidates and evaluates the integration of AI in decision-making.", "methodology"),
    ("In particular, a k-fold cross-validation scheme is performed over the machine learning models.", "methodology"),
    ("The study concludes that full integration of AI can improve shareholders' wealth.", "finding"),
    ("This study finds that usage-based pricing improves retention.", "finding"),
    ("Subscription-based AI SaaS firms reported gross margins of 60-70% in 2024.", "finding"),
])
def test_claim_kind(text, kind):
    from research_swarm.intelligence import nlp

    assert nlp.claim_kind(text) == kind


def test_key_findings_exclude_methodology_statements():
    from research_swarm.synthesis.thematic_synthesis import key_findings

    cb = {"m": {"text": "The search strategy used Boolean operators.", "verification": "verified", "evidence_basis": "full_text",
                "flags": ["kind:methodology"]},
          "f": {"text": "AI SaaS margins were 60%.", "verification": "partially_supported", "evidence_basis": "abstract", "flags": []}}
    kf = key_findings([{"angle": "a", "supporting": ["m", "f"], "opposing": []}], cb)
    assert [k["claim_id"] for k in kf] == ["f"]


@pytest.mark.parametrize("text,ok", [
    ("Artificial intelligence in marketing market size, share & COVID-19 impact analysis, 2021–2028.", False),
    ("Figure 10: Determinants and Outcomes of Decision-Making Agility in SMEs.", False),
    ("AI startups in India raised $1.2 billion in 2024.", True),
    ("Subscription revenue grew 40% year on year.", True),
    ("Gross margins of AI SaaS firms are lower than classic SaaS.", True),
])
def test_is_statement(text, ok):
    from research_swarm.intelligence import nlp

    assert nlp.is_statement(text) is ok


def test_garbled_table_rows_are_detected():
    from research_swarm.intelligence import nlp

    assert nlp.is_garbled_table_row("|  |  | underdeveloped areas | = 11 | x |")
    assert not nlp.is_garbled_table_row("| SaaS | 2024 | 18% |")


@pytest.mark.parametrize("text,ref", [
    ("Journal of value creating in Business Management, 4(1), 192-214. https://doi.org/10.22034/jvcbm.2023.419093.1211 "
     "(In Persian) Sharma, M. (2023) A study: How AI is incorporated in banking.", True),
    ("Smith, J., & Lee, K. (2021). AI pricing models. Journal of Business, 12(3), 45-67.", True),
    ("AI startups in India raised $1.2 billion in 2024 (Smith et al., 2024).", False),
    ("Gross margins fell to 52% in 2023, according to the company's 10-K filing.", False),
])
def test_reference_entries_are_not_statements(text, ref):
    from research_swarm.intelligence import nlp

    assert nlp.is_reference_entry(text) is ref
    if ref:
        assert not nlp.is_statement(text)
