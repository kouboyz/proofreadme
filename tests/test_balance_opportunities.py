"""Check which rules the sealed inputs can exercise, without sampling a model."""

from collections import Counter
from hashlib import sha256
from itertools import combinations
from pathlib import Path

from proofreadme.analysis import analyze
from proofreadme.generation.balance import balance
from proofreadme.generation.protection import protect
from proofreadme.generation.selection import prepare
from proofreadme.generation.supplement import supplement
from tools.balance_controls import control_sources


def test_independent_fixtures_are_byte_identical_to_the_precommitted_set():
    root = Path("fixtures/phase6n")
    manifest = "".join(
        p.relative_to(root).as_posix()
        + "\0"
        + sha256(p.read_bytes()).hexdigest()
        + "\n"
        for p in sorted(root.rglob("*"))
        if p.is_file()
    )
    assert (
        sha256(manifest.encode()).hexdigest()
        == "8b55c1b70a3b6e7ff26518928229bb557fc95b91331414abbafa52b9a8a4c5a1"
    )


def test_rule_opportunities_before_and_after_e3_protection():
    # Each possible five-ID input counts once, even if E3 sends several to the
    # same final selection. These counts are not empirical model probabilities.
    possible, after_e3 = Counter(), Counter()
    choices = 0
    for key, source in control_sources(Path("fixtures"), "holdout").items():
        pool = prepare(analyze(source))
        reserved = protect(pool, 1)
        for answer in combinations(range(1, len(pool.candidates) + 1), 5):
            choices += 1
            _, direct = balance(pool, list(answer), [], "update_balance")
            possible.update(
                (key, s.rule) for s in direct.steps if s.status == "applied"
            )
            initial, _ = supplement(pool, list(answer), reserved, batch=True)
            result, log = balance(pool, initial, reserved, "update_balance")
            after_e3.update((key, s.rule) for s in log.steps if s.status == "applied")
            assert len(result) == len(set(result)) == 5
            assert {slot.id for slot in reserved}.intersection(initial) <= set(result)
            assert {pool.candidates[i - 1].module for i in initial} == {
                pool.candidates[i - 1].module for i in result
            }
    assert choices == 4532
    assert possible == {("batch-01", "job"): 36, ("mixed-01", "job"): 168}
    assert after_e3 == {("batch-01", "job"): 14, ("mixed-01", "job"): 84}
