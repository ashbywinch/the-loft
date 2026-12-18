def test_tools_importable() -> None:
    """Scaffold guard: the loft package must import cleanly."""
    import loft  # noqa: F401
    import loft.records  # noqa: F401
