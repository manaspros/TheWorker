import pytest
import story


@pytest.mark.live
def test_HC01_paperwork_case_is_done_only_on_the_offices_signed_receipt() -> None:
    """Needs the project's Postgres. See story.py for what it asserts."""
    story.play()
