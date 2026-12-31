import os

import pytest


@pytest.fixture
def syntax(monkeypatch):
    calls = []

    def check(markdown, diagram, *_):
        calls.append((markdown, diagram))
        return {
            "markdownlint": "passed",
            "mermaid": "passed" if diagram else "not_applicable",
        }

    monkeypatch.setattr("proofreadme.verification.checks.check_syntax", check)
    return calls


@pytest.fixture
def pipeline_syntax(request):
    if os.environ.get("PROOFREADME_REAL_SYNTAX") != "1":
        request.getfixturevalue("syntax")
