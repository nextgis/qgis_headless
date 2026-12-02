import pytest

from qgis_headless import (
    CRS,
    LT_RASTER,
    SF_SLD,
    InvalidCRSError,
    InvalidLayerSource,
    Layer,
    QgisHeadlessError,
    Style,
    StyleTypeMismatch,
    StyleValidationError,
)


def test_exception():
    geom_type_mismatch = StyleTypeMismatch("StyleTypeMismatch")
    assert isinstance(geom_type_mismatch, StyleValidationError)

    style_validation_error = StyleValidationError("StyleValidationError")
    assert isinstance(style_validation_error, QgisHeadlessError)


@pytest.mark.parametrize(
    "make_error, expected_type, parent",
    [
        (lambda: CRS.from_epsg(0), InvalidCRSError, QgisHeadlessError),
        (lambda: Layer.from_ogr(""), InvalidLayerSource, QgisHeadlessError),
        (lambda: Style.from_string(""), StyleValidationError, QgisHeadlessError),
        (
            lambda: Style.from_string("", layer_type=LT_RASTER, format=SF_SLD),
            StyleTypeMismatch,
            StyleValidationError,
        ),
    ],
)
def test_native_exception_translation(make_error, expected_type, parent):
    with pytest.raises(parent) as caught:
        make_error()
    assert type(caught.value) is expected_type
    assert str(caught.value)
