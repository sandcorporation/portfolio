"""Cover images below the recommended size are saved with a warning, never refused (#133)."""

import pytest

from content.models import Media
from mcpserver.tools import with_cover_warning
from services.media import cover_size_warning


def _media(width: int | None, height: int | None, pk: int = 1) -> Media:
    return Media(pk=pk, width=width, height=height)


@pytest.mark.parametrize(
    ("width", "height"),
    [(2400, 950), (1800, 900), (3000, 1000)],
)
def test_a_wide_cover_has_no_warning(width: int, height: int) -> None:
    assert cover_size_warning(_media(width, height)) is None


@pytest.mark.parametrize(
    ("width", "height"),
    [(1440, 900), (1000, 400), (2400, 1600), (1799, 600)],
)
def test_a_narrow_or_square_cover_names_both_sizes(width: int, height: int) -> None:
    text = cover_size_warning(_media(width, height))
    assert text is not None
    assert f"{width}x{height}" in text and "1800" in text and "2:1" in text


def test_an_unknown_size_or_no_cover_passes_silently() -> None:
    assert cover_size_warning(None) is None
    assert cover_size_warning(_media(None, None)) is None
    assert cover_size_warning(_media(2400, None)) is None


def test_no_cover_id_adds_no_warnings_key() -> None:
    assert with_cover_warning({"slug": "x"}, None) == {"slug": "x"}
