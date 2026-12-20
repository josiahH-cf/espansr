"""Contract for the bundled criteria-first shopping prompt."""

import json
from pathlib import Path

from espansr.core.templates import Template
from espansr.integrations.validate import validate_template

ROOT = Path(__file__).resolve().parents[1]


def test_shopping_prompt_filters_offers_before_ranking():
    data = json.loads((ROOT / "templates/shopping.json").read_text(encoding="utf-8"))
    template = Template.from_dict(data)

    assert template.trigger == ":shopping"
    assert validate_template(template) == []
    assert template.variables == []

    prompt = template.content
    assert prompt.endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")
    eligible = prompt.index("## Establish eligibility first")
    verify = prompt.index("## Verify each offer")
    rank = prompt.index("Compare only verified eligible offers.")
    assert eligible < verify < rank
    assert "Keep generic or warehouse stock separate" in prompt
    assert "pickup at the named store" in prompt
    assert "required quantity, destination, deadline, and fulfillment method" in prompt
    assert "An unknown that prevents proving a hard requirement" in prompt
    assert "no verified match" in prompt
    assert "live fulfillment is unconfirmed, list it separately" in prompt
    assert "link or step needed to confirm it" in prompt
    assert "Keep it out of the eligible comparison" in prompt
    assert "Do not add anything to a cart, reserve it, or purchase it" in prompt
