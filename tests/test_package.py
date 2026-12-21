from mcp_release_check import __version__


def test_package_exposes_valid_alpha_version() -> None:
    assert __version__ == "0.1.0"

def test_context_transition_schema_is_included_in_the_package() -> None:
    from importlib.resources import files

    schema = files("mcp_release_check.schemas").joinpath(
        "context-transition-run.schema.json"
    )
    assert schema.is_file()
