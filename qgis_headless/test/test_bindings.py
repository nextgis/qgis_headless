import operator
import pickle
import weakref

import pytest

import qgis_headless as qh
from qgis_headless.util import EXTENT_ONE


@pytest.mark.parametrize(
    "enum_type, owner, prefix",
    [
        (qh.Layer.GeometryType, qh.Layer, ""),
        (qh.Layer.AttributeType, qh.Layer, ""),
        (qh.LayerType, qh, ""),
        (qh.LogLevel, qh, ""),
        (qh.StyleFormat, qh, "SF_"),
    ],
)
def test_enum_exports(enum_type, owner, prefix):
    for name, member in enum_type.__members__.items():
        assert getattr(owner, prefix + name) is member
        assert enum_type(member.value) == member
        assert int(member) == operator.index(member) == member.value
        assert member != member.value
        assert pickle.loads(pickle.dumps(member)) == member


def test_svg_resolver_exception(shared_datadir, reset_svg_paths):
    style_path = shared_datadir / "zero/marker.qml"
    error = RuntimeError("resolver failed")

    def resolver(source):
        assert source == "marker.svg"
        raise error

    for load, source in [
        (qh.Style.from_file, style_path),
        (qh.Style.from_string, style_path.read_bytes()),
    ]:
        with pytest.raises(RuntimeError) as caught:
            load(source, svg_resolver=resolver)
        assert caught.value is error
        assert isinstance(load(source, svg_resolver=None), qh.Style)


@pytest.mark.parametrize("empty", [False, True], ids=["Image", "RawData"])
def test_memoryview_outlives_owner(empty):
    if empty:
        owner = qh.RawData()
    else:
        request = qh.MapRequest()
        request.set_crs(qh.CRS.from_epsg(3857))
        owner = request.render_image(EXTENT_ONE, (2, 2))

    view = owner.to_bytes()
    assert isinstance(view, memoryview)
    assert view.readonly and view.format == "B" and view.ndim == 1
    assert view.nbytes == (0 if empty else 16)
    expected = bytes(view)[1:]
    owner_ref = weakref.ref(owner)
    sliced = view[1:]
    view.release()
    del owner

    assert owner_ref() is not None
    assert bytes(sliced) == expected
    sliced.release()
    assert owner_ref() is None
