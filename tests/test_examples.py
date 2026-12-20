import json  # noqa: I001
from pathlib import Path

from jsonschema import Draft202012Validator

from mcp_release_check.engine import compare_snapshots
from mcp_release_check.loader import load_consumer_profile, load_snapshot


ROOT = Path(__file__).resolve().parents[1]


def test_documented_example_produces_breaking_verdict():
    baseline = load_snapshot(ROOT / "examples/baseline.snapshot.json")
    candidate = load_snapshot(ROOT / "examples/candidate.snapshot.json")
    profile = load_consumer_profile(ROOT / "examples/consumer-profile.json")

    report = compare_snapshots(baseline, candidate, profile)

    assert report.status == "BREAKING"
    assert report.comparable is True


def test_published_json_schemas_are_valid_and_accept_examples():
    snapshot_schema = json.loads(
        (ROOT / "schemas/snapshot.schema.json").read_text(encoding="utf-8")
    )
    profile_schema = json.loads(
        (ROOT / "schemas/consumer-profile.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator.check_schema(snapshot_schema)
    Draft202012Validator.check_schema(profile_schema)

    for name in ("baseline.snapshot.json", "candidate.snapshot.json"):
        document = json.loads(
            (ROOT / "examples" / name).read_text(encoding="utf-8")
        )
        Draft202012Validator(snapshot_schema).validate(document)

    profile = json.loads(
        (ROOT / "examples/consumer-profile.json").read_text(encoding="utf-8")
    )
    Draft202012Validator(profile_schema).validate(profile)
