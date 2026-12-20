from mcp_tool_contract import __version__


def test_package_exposes_valid_alpha_version() -> None:
    assert __version__ == "0.1.0"
