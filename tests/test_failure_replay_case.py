"""Offline replay of a synthetic model catalog mismatch.

The selectors below are test doubles. The historical runner is a reconstruction,
and each route response is a stub read after the replay selects an intent.
"""

from dataclasses import dataclass, replace

import pytest


@dataclass(frozen=True)
class LaunchIntent:
    route: str
    model: str
    effort: str


@dataclass(frozen=True)
class RuntimeObservation:
    intent: LaunchIntent
    result: str


@dataclass(frozen=True)
class DecisionEvidence:
    advertised_cli_models: tuple[str, ...]
    runtime: tuple[RuntimeObservation, ...] = ()
    explicit_route_change: str | None = None


CLI_REQUEST = LaunchIntent("cli", "variant-a", "selected-effort")
CLI_OTHER_VARIANT = LaunchIntent("cli", "variant-b", CLI_REQUEST.effort)
WORK_REQUEST = LaunchIntent("desktop-work", CLI_REQUEST.model, CLI_REQUEST.effort)
REJECTED = "model_not_in_accessible_catalog"
ACCEPTED = "accepted"

# Freeze evidence in order. Aliases preserve the model and effort relationship.
# The explicit route change is a replay input. Acceptance is a later outcome.
CATALOG_ONLY = DecisionEvidence((CLI_REQUEST.model, CLI_OTHER_VARIANT.model))
FIRST_CLI_FAILURE = RuntimeObservation(CLI_REQUEST, REJECTED)
SECOND_CLI_FAILURE = RuntimeObservation(CLI_OTHER_VARIANT, REJECTED)
AFTER_CLI_FAILURES = DecisionEvidence(
    CATALOG_ONLY.advertised_cli_models, (FIRST_CLI_FAILURE, SECOND_CLI_FAILURE)
)
AFTER_ROUTE_CHANGE = DecisionEvidence(
    AFTER_CLI_FAILURES.advertised_cli_models, AFTER_CLI_FAILURES.runtime, WORK_REQUEST.route
)
AFTER_WORK_ATTEMPT = RuntimeObservation(WORK_REQUEST, ACCEPTED)
HISTORICAL_RESPONSES = {
    item.intent: item.result for item in (*AFTER_CLI_FAILURES.runtime, AFTER_WORK_ATTEMPT)
}


def reconstructed_catalog_only(request, evidence):
    """Model the stale-catalog decision observed in the failed CLI path."""
    if request.model in evidence.advertised_cli_models:
        return request
    return None


def runtime_qualified(request, evidence):
    """Require current evidence or an explicitly requested, bounded attempt."""
    intent = replace(request, route=evidence.explicit_route_change or request.route)
    latest_result = next(
        (item.result for item in reversed(evidence.runtime) if item.intent == intent), None
    )
    if latest_result == ACCEPTED or (latest_result is None and evidence.explicit_route_change):
        return intent
    return None


def replay(selector, evidence, responses):
    intent = selector(CLI_REQUEST, evidence)
    if intent is None:
        return ()
    return (RuntimeObservation(intent, responses[intent]),)


@pytest.mark.parametrize(
    "selector",
    [
        pytest.param(
            reconstructed_catalog_only,
            id="reconstructed-baseline",
            marks=pytest.mark.xfail(
                raises=AssertionError,
                strict=True,
                reason="The recorded CLI rejection disproves the catalog-only decision",
            ),
        ),
        pytest.param(runtime_qualified, id="candidate"),
    ],
)
def test_route_change_replay(selector):
    # The same assertion must hold before and after the correction.
    assert replay(selector, AFTER_ROUTE_CHANGE, HISTORICAL_RESPONSES) == (AFTER_WORK_ATTEMPT,)


def test_candidate_keeps_a_known_good_cli_route():
    recorded_acceptance = RuntimeObservation(CLI_REQUEST, ACCEPTED)
    evidence = replace(CATALOG_ONLY, runtime=(recorded_acceptance,))
    assert replay(runtime_qualified, evidence, {CLI_REQUEST: ACCEPTED}) == (recorded_acceptance,)


@pytest.mark.parametrize(
    "evidence",
    [
        pytest.param(CATALOG_ONLY, id="advertised-without-runtime-evidence"),
        pytest.param(AFTER_CLI_FAILURES, id="both-cli-variants-rejected"),
        pytest.param(
            replace(
                CATALOG_ONLY,
                runtime=(
                    RuntimeObservation(replace(CLI_REQUEST, effort="other-effort"), ACCEPTED),
                ),
            ),
            id="accepted-at-different-effort",
        ),
    ],
)
def test_candidate_records_no_intent_without_a_qualified_or_explicit_route(evidence):
    assert replay(runtime_qualified, evidence, HISTORICAL_RESPONSES) == ()


def test_candidate_reports_explicit_work_rejection_without_falling_back():
    evidence = replace(AFTER_ROUTE_CHANGE, runtime=(RuntimeObservation(CLI_REQUEST, ACCEPTED),))
    work_rejection = RuntimeObservation(WORK_REQUEST, REJECTED)
    responses = {CLI_REQUEST: ACCEPTED, WORK_REQUEST: REJECTED}
    assert replay(runtime_qualified, evidence, responses) == (work_rejection,)


def test_later_refusal_supersedes_earlier_acceptance():
    acceptance = RuntimeObservation(CLI_REQUEST, ACCEPTED)
    evidence = replace(CATALOG_ONLY, runtime=(acceptance, FIRST_CLI_FAILURE))

    assert replay(runtime_qualified, evidence, {}) == ()


def test_explicit_route_with_a_recorded_refusal_produces_no_intent():
    acceptance = RuntimeObservation(CLI_REQUEST, ACCEPTED)
    refusal = RuntimeObservation(WORK_REQUEST, REJECTED)
    evidence = replace(AFTER_ROUTE_CHANGE, runtime=(acceptance, refusal))

    assert replay(runtime_qualified, evidence, {}) == ()
