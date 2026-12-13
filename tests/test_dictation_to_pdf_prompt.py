"""Contract for the bundled dictation-to-PDF prompt."""

import json
from pathlib import Path

from espansr.core.templates import Template
from espansr.integrations.validate import validate_template

ROOT = Path(__file__).resolve().parents[1]


def test_pdf_prompt_requires_a_reviewed_downloadable_artifact():
    data = json.loads((ROOT / "templates/dictation_to_pdf.json").read_text(encoding="utf-8"))
    template = Template.from_dict(data)

    assert template.trigger == ":dictation-to-pdf"
    assert template.produces == ["pdf"]
    assert template.variables == []
    assert validate_template(template) == []

    prompt = template.content
    assert prompt.endswith("USER CONTEXT, GOAL, OR NOTES BELOW. IGNORE IF BLANK.\n\n")
    assert "Ask one focused question only when a missing decision materially changes" in prompt
    assert "preserve requested links and assets" in prompt
    assert "when it shows something the reader needs to understand or do" in prompt
    generate = prompt.index("Generate an actual PDF")
    inspect = prompt.index("Render and inspect every page")
    deliver = prompt.index("return its downloadable attachment or link")
    assert generate < inspect < deliver
    assert "clipping, overlap, readability, pagination" in prompt
    assert "links are clickable and point to the intended destinations" in prompt
    assert "Fix defects and rerender" in prompt
    assert "what remains unverified" in prompt
