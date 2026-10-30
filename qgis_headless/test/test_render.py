import os
import os.path
import time
from binascii import a2b_hex
from itertools import product
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

import pytest
from pytest import approx

from qgis_headless import (
    CRS,
    Layer,
    LayerSchema,
    MapRequest,
    Style,
    StyleFormat,
    StyleTypeMismatch,
    set_svg_paths,
)
from qgis_headless.util import (
    EXTENT_ONE,
    RED,
    WKB_POINT_00,
    image_stat,
    render_raster,
    render_vector,
    to_pil,
)

from .known_issues import Issues
from .raster_styles import raster_style_xml

WKB_MSC = a2b_hex("01010000005070B1A206CF42409CDCEF5014E04B40")  # POINT (37.61739 55.75062)
EPSG_4326_WKT = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AXIS["Latitude",NORTH],AXIS["Longitude",EAST],AUTHORITY["EPSG","4326"]]'
EPSG_3395_WKT = 'PROJCS["WGS 84 / World Mercator",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]],PROJECTION["Mercator_1SP"],PARAMETER["central_meridian",0],PARAMETER["scale_factor",1],PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1,AUTHORITY["EPSG","9001"]],AXIS["Easting",EAST],AXIS["Northing",NORTH],AUTHORITY["EPSG","3395"]]'


def test_contour(save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "contour/data.geojson"
    style = (shared_datadir / "contour/rgb.qml").read_text()

    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    img = save_img(render_vector(data, style, extent, 1024))
    stat = image_stat(img)

    assert stat.alpha.min == 0, "There are no transparent pixels found"
    assert stat.red.max == 255, "Labels aren't visible"
    assert stat.green.max == 255, "Primary lines aren't visible"
    assert stat.blue.max == 255, "Primary lines aren't visible"

    assert 3 < stat.red.mean < 4.05
    assert 12 < stat.green.mean < 13
    assert 29 < stat.blue.mean < 30


@pytest.mark.parametrize("format", ["qml", "sld"])
def test_format(format, save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "contour/data.geojson"
    style = (shared_datadir / f"contour/red.{format}").read_text()

    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    img = save_img(
        render_vector(
            data,
            style,
            extent,
            1024,
            style_format=getattr(StyleFormat, format.upper()),
        )
    )
    stat = image_stat(img)

    assert stat.alpha.min == 0, "No transparent pixels found"
    assert stat.red.max == 255, "Red lines aren't visible"
    assert stat.green.max == 0, "Green channel not empty"
    assert stat.blue.max == 0, "Blue channel not empty"


def test_contour_pdf(shared_datadir, reset_svg_paths):
    layer = Layer.from_ogr(shared_datadir / "contour/data.geojson")
    style = Style.from_file(shared_datadir / "contour/rgb.qml")

    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    req = MapRequest()
    req.set_dpi(96)
    req.set_crs(CRS.from_epsg(3857))
    req.add_layer(layer, style)

    with NamedTemporaryFile() as f:
        req.export_pdf(f.name, extent, (256, 256))
        assert os.stat(f.name).st_size > 100


def test_opacity(save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "contour/data.geojson"
    style = (shared_datadir / "contour/opacity.qml").read_text()

    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    img = save_img(render_vector(data, style, extent, 1024))
    stat = image_stat(img)

    assert stat.alpha.min == 0, "There are no transparent pixels found"
    assert stat.alpha.max == 127, "Maximum alpha must be 127 (50%)"


def test_rule_based_labeling(save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "contour/data.geojson"
    style = (shared_datadir / "contour/rbl.qml").read_text()

    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    img = save_img(render_vector(data, style, extent, 1024))

    stat = image_stat(img)
    assert stat.green.max == 255, "Green labels aren't visible"
    assert stat.blue.max == 255, "Blue labels aren't visible"


@pytest.mark.parametrize("style_name", ["rgb", "rbl", "opacity"])
def test_cached_style_reuse(style_name, shared_datadir):
    data = shared_datadir / "contour/data.geojson"
    style = Style.from_file(shared_datadir / f"contour/{style_name}.qml")
    plain = Style.from_file(shared_datadir / "contour/red.qml")
    exported = style.to_string()
    attributes = style.used_attributes()
    extent = (9757454.0, 6450871.0, 9775498.0, 6465163.0)

    def render(layer, current_style):
        request = MapRequest()
        request.set_crs(CRS.from_epsg(3857))
        request.set_dpi(96)
        request.add_layer(layer, current_style)
        return to_pil(request.render_image(extent, (256, 256))).tobytes()

    expected = render(Layer.from_ogr(data), style)
    expected_plain = render(Layer.from_ogr(data), plain)
    assert expected != expected_plain
    layer = Layer.from_ogr(data)
    for _ in range(3):
        assert render(layer, style) == expected
        # Replacing a cached style must clear its labeling and opacity state.
        assert render(layer, plain) == expected_plain
        assert render(Layer.from_ogr(data), style) == expected
    assert style.to_string() == exported
    assert style.used_attributes() == attributes


@pytest.mark.parametrize("legacy", [False, True])
def test_cached_raster_style_reuse(legacy, shared_datadir):
    data = shared_datadir / "raster/rounds.tif"
    root = ET.fromstring((shared_datadir / "raster/inverted.qml").read_text())
    if legacy:
        pipe = root.find("pipe")
        root.remove(pipe)
        root.extend(pipe)
    style = Style.from_string(ET.tostring(root, encoding="unicode"))
    plain = Style.from_file(shared_datadir / "raster/rounds.qml")
    exported = style.to_string()
    extent = (251440.0, 5977974.0, 1978853.0, 7505647.0)

    def render(layer, current_style):
        return render_raster(layer, current_style, extent).tobytes()

    expected = render(Layer.from_gdal(data), style)
    expected_plain = render(Layer.from_gdal(data), plain)
    assert expected != expected_plain
    layer = Layer.from_gdal(data)
    for _ in range(3):
        assert render(layer, style) == expected
        assert render(layer, plain) == expected_plain
        assert render(Layer.from_gdal(data), style) == expected
    assert style.to_string() == exported


@pytest.mark.parametrize(
    "style_file,data_file,extent,render",
    [
        (
            "raster/rounds_334.qml",
            "raster/rounds.tif",
            (251440.0, 5977974.0, 1978853.0, 7505647.0),
            render_raster,
        ),
        (
            "raster/inverted.qml",
            "raster/rounds.tif",
            (251440.0, 5977974.0, 1978853.0, 7505647.0),
            render_raster,
        ),
        (
            "contour/rbl.qml",
            "contour/data.geojson",
            (9757454.0, 6450871.0, 9775498.0, 6465163.0),
            render_vector,
        ),
    ],
)
def test_style_xml_non_rendering_nodes(style_file, data_file, extent, render, shared_datadir):
    qml = (shared_datadir / style_file).read_text()
    root = ET.fromstring(qml)
    for element in tuple(root.iter()):
        element.insert(0, ET.Comment("Ignored by style import"))
        element.insert(1, ET.ProcessingInstruction("style-test", "ignored"))
    decorated = (
        '<?xml version="1.0"?>\n<?style-test ignored?>\n'
        '<!DOCTYPE qgis PUBLIC "http://mrcc.com/qgis.dtd" "SYSTEM">\n'
        + ET.tostring(root, encoding="unicode")
    )

    data = shared_datadir / data_file
    expected = render(data, Style.from_string(qml), extent, (256, 256))
    actual = render(data, Style.from_string(decorated), extent, (256, 256))
    assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    "renderer_type", ["multibandcolor", "singlebandgray", "paletted", "singlebandpseudocolor"]
)
@pytest.mark.parametrize(
    "algorithm",
    [
        "NoEnhancement",
        "StretchToMinimumMaximum",
        "StretchAndClipToMinimumMaximum",
        "ClipToMinimumMaximum",
    ],
)
@pytest.mark.parametrize("with_schema", [False, True])
def test_cog_style_provider_types(renderer_type, algorithm, shared_datadir, with_schema):
    root = raster_style_xml(shared_datadir, renderer_type, algorithm)
    schema = (
        LayerSchema.raster(CRS.from_epsg(3857), ["Byte"] * 3, 5077, 4822) if with_schema else None
    )
    style = Style.from_string(ET.tostring(root, encoding="unicode"), layer_schema=schema)
    # Compare equivalent XML layouts. Both may use the optimized strategy;
    # style_equivalence.py provides the independent baseline-binary oracle.
    pipe = root.find("pipe")
    root.remove(pipe)
    root.extend(pipe)
    reference = Style.from_string(ET.tostring(root, encoding="unicode"))
    exported = style.to_string()
    filenames = ["cog-rgb-byte.tif", "cog-rgb-uint16.tif"]
    if renderer_type != "multibandcolor":
        filenames.append("cog-gray-float32.tif")
    extent = (251440.0, 5977974.0, 1978853.0, 7505647.0)
    for filename in filenames * 2:
        data = shared_datadir / "raster" / filename
        expected = render_raster(Layer.from_gdal(data), reference, extent)
        actual = render_raster(Layer.from_gdal(data), style, extent)
        assert expected.getchannel("A").getbbox() is not None
        assert actual.tobytes() == expected.tobytes(), filename
    assert style.to_string() == exported


@pytest.mark.parametrize("with_schema", [False, True])
@pytest.mark.parametrize("configured", [False, True])
def test_partial_raster_style_preserves_renderer(shared_datadir, with_schema, configured):
    extent = (251440.0, 5977974.0, 1978853.0, 7505647.0)
    layer = Layer.from_gdal(shared_datadir / "raster/cog-gray-float32.tif")
    initial = Style.from_defaults()
    if configured:
        root = raster_style_xml(shared_datadir, "singlebandgray")
        initial = Style.from_string(ET.tostring(root, encoding="unicode"))
    expected = render_raster(layer, initial, extent)
    assert expected.getchannel("A").getbbox() is not None
    schema = LayerSchema.raster(CRS.from_epsg(3857), ["Float32"], 64, 64) if with_schema else None
    partial = Style.from_string(
        '<qgis><pipe><provider><resampling enabled="false"/></provider></pipe></qgis>',
        layer_schema=schema,
    )
    for _ in range(2):
        assert render_raster(layer, partial, extent).tobytes() == expected.tobytes()


def test_marker_simple(save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/marker.qml").read_text()

    set_svg_paths([str(shared_datadir / "marker-blue")])
    img = save_img(render_vector(data, style, EXTENT_ONE, 256))

    stat = image_stat(img)
    assert stat.red.max == stat.green.max == 0, "Unexpected data in red or green channel"
    assert stat.blue.max == 255, "Blue marker is missing"


def test_marker_change(shared_datadir, reset_svg_paths):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/marker.qml").read_text()

    # Render with blue marker in SVG paths
    set_svg_paths([str(shared_datadir / "marker-blue")])
    img = render_vector(data, style, EXTENT_ONE, 256)
    assert image_stat(img).blue.max == 255, "Blue marker is missing"

    # Render with green marker in SVG paths
    set_svg_paths([str(shared_datadir / "marker-green")])
    img = render_vector(data, style, EXTENT_ONE, 256)
    assert image_stat(img).green.max == 255, "Green marker is missing"


@pytest.mark.skipif(
    not os.path.exists("/usr/share/qgis/svg"),
    reason="Builtin SVG icons are missing",
)
def test_svg_builtin(shared_datadir, reset_svg_paths):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/builtin.qml").read_text()

    set_svg_paths(["/usr/share/qgis/svg"])

    layer = Layer.from_ogr(data)
    style = Style.from_string(style)

    img = render_vector(layer, style, EXTENT_ONE, 256)
    assert image_stat(img).red.max == 255, "Red marker is missing"


@pytest.mark.parametrize(
    "icon, svg_resolver",
    [
        pytest.param("rect", None, id="rect-none"),
        pytest.param("camera", None, id="camera-none"),
        pytest.param("rect", lambda p: p, id="rect-dummy"),
        pytest.param("camera", lambda p: p, id="camera-dummy"),
    ],
)
def test_svg_colorize(icon, svg_resolver, save_img, shared_datadir, reset_svg_paths):
    layer = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / f"zero/svg-colorize-{icon}.qml").read_text()

    img = save_img(render_vector(layer, style, EXTENT_ONE, 256, svg_resolver=svg_resolver))
    assert image_stat(img).red.max == 255, "Red fill is missing"
    assert image_stat(img).green.max == 255, "Green outline is missing"


def test_svg_resolver(shared_datadir, reset_svg_paths):
    data = shared_datadir / "zero/data.geojson"
    style_marker = (shared_datadir / "zero/marker.qml").read_text()

    color = None
    resolved = []

    def _resolver(source):
        target = str((shared_datadir / f"marker-{color}" / source).resolve())
        resolved.append(source)
        return target

    color = "blue"
    resolved.clear()

    img = render_vector(data, style_marker, EXTENT_ONE, 256, svg_resolver=_resolver)
    assert resolved == ["marker.svg"], "Marker isn't resolved"
    assert image_stat(img).blue.max == 255, "Blue marker is missing"

    color = "green"
    resolved.clear()

    img = render_vector(data, style_marker, EXTENT_ONE, 256, svg_resolver=_resolver)
    assert resolved == ["marker.svg"], "Marker isn't resolved"
    assert image_stat(img).green.max == 255, "Green marker is missing"

    color = "missing"
    resolved.clear()

    img = render_vector(data, style_marker, EXTENT_ONE, 256, svg_resolver=_resolver)

    stat = image_stat(img)
    assert resolved == ["marker.svg"], "Marker isn't resolved"
    assert stat.red.min == stat.green.min == stat.blue.min == 0, "Black question mark is missing"

    style_svg_fill = (shared_datadir / "zero/svg-fill.qml").read_text()

    color = "blue"
    resolved.clear()

    img = render_vector(data, style_svg_fill, EXTENT_ONE, 256, svg_resolver=_resolver)
    assert resolved == ["marker.svg"], "Marker isn't resolved"
    assert image_stat(img).blue.max == 255, "Blue marker is missing"


@pytest.mark.timeout(15)
def test_marker_url(save_img, shared_datadir, reset_svg_paths, capfd, svg_http_url):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/marker-url.qml").read_text()
    root = ET.fromstring(style)
    root.find(".//prop[@k='name']").set("v", svg_http_url)
    style = ET.tostring(root, encoding="unicode")

    img = save_img(render_vector(data, style, EXTENT_ONE, 256))

    captured = capfd.readouterr()
    assert captured.out.strip() == "", "QGIS stdout output was captured"
    assert captured.err.strip() == "", "QGIS stderr output was captured"

    stat = image_stat(img)
    assert stat.red.max == 255 and stat.green.max == stat.blue.max == 0, "Red marker is missing"


@pytest.mark.parametrize("path_mode", ["absolute", "relative", "search_path"])
def test_svg_cache(shared_datadir, reset_svg_paths, monkeypatch, path_mode):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/marker.qml").read_text()
    marker = (shared_datadir / "marker-blue" / "marker.svg").resolve()

    layer = Layer.from_ogr(data)
    if path_mode == "absolute":
        style = Style.from_string(style, svg_resolver=lambda _: str(marker))
    elif path_mode == "relative":
        monkeypatch.chdir(shared_datadir)
        style = Style.from_string(style, svg_resolver=lambda _: "marker-blue/marker.svg")
    else:
        set_svg_paths([str(marker.parent)])
        style = Style.from_string(style)

    req = MapRequest()
    req.set_crs(CRS.from_epsg(3857))
    req.add_layer(layer, style)

    rendered_image = req.render_image(EXTENT_ONE, (256, 256))
    img = to_pil(rendered_image)
    assert image_stat(img).blue.max == 255, "Blue marker is missing"

    marker.unlink()  # Remove marker file from directory

    # And render again
    rendered_image = req.render_image(EXTENT_ONE, (256, 256))
    img = to_pil(rendered_image)
    assert image_stat(img).blue.max == 255, "Marker is missing in same MapRequest"

    # Recreata MapRequest with same Layer and Style
    req = MapRequest()
    req.set_crs(CRS.from_epsg(3857))
    req.add_layer(layer, style)

    # And render again
    rendered_image = req.render_image(EXTENT_ONE, (256, 256))
    img = to_pil(rendered_image)
    assert image_stat(img).blue.max == 255, "Marker is missing in new MapRequest"


def test_legend_svg_resolver(save_img, shared_datadir, reset_svg_paths):
    data = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / "zero/marker.qml").read_text()
    marker = (shared_datadir / "marker-blue" / "marker.svg").resolve()

    req = MapRequest()
    req.set_dpi(96)
    req.set_crs(CRS.from_epsg(3857))

    req.add_layer(
        Layer.from_ogr(data),
        Style.from_string(style, svg_resolver=lambda _: str(marker)),
        label="Marker",
    )

    rendered_legend = req.render_legend()
    img = save_img(to_pil(rendered_legend))

    stat = image_stat(img)
    assert stat.blue.max == 255, "Blue marker is missing"


@pytest.mark.parametrize(
    "svg_path, layer_file, style_file",
    (
        pytest.param("marker-param", "zero/data.geojson", "zero/marker-param.qml", id="fill-path"),
        pytest.param(None, "zero/data.geojson", "zero/marker-param-embed.qml", id="fill-embed"),
        pytest.param("marker-param", "poly.geojson", "svg/stroke-file.qml", id="outline-path"),
    ),
)
def test_svg_parametrized(
    svg_path, layer_file, style_file, save_img, shared_datadir, reset_svg_paths
):
    data = shared_datadir / layer_file
    style = (shared_datadir / style_file).read_text()

    if svg_path is not None:
        set_svg_paths([str(shared_datadir / svg_path)])
    img = save_img(render_vector(data, style, EXTENT_ONE, 256))
    stat = image_stat(img)

    assert stat.red.max == 0
    assert stat.green.max == 255
    assert stat.blue.max == 0


@pytest.mark.parametrize(
    "crs, extent, extent_empty",
    (
        pytest.param(
            CRS.from_epsg(4326),
            (37.60, 55.74, 37.62, 55.76),
            (37.60, 57.74, 37.62, 57.76),
            id="from EPSG:4326",
        ),
        pytest.param(
            CRS.from_wkt(EPSG_4326_WKT),
            (37.60, 55.74, 37.62, 55.76),
            (37.60, 57.74, 37.62, 57.76),
            id="from WKT EPSG:4326",
        ),
        pytest.param(
            CRS.from_epsg(3857),
            (4187547.0, 7508930.0, 4187549.0, 7508932.0),
            (4187547.0, 7473582.0, 4187549.0, 7473584.0),
            id="from EPSG:3857",
        ),
        pytest.param(
            CRS.from_wkt(EPSG_3395_WKT),
            (4187547.0, 7473582.0, 4187549.0, 7473584.0),
            (4187547.0, 7508930.0, 4187549.0, 7508932.0),
            id="from WKT EPSG:3395",
        ),
    ),
)
def test_render_crs(crs, extent, extent_empty, save_img, shared_datadir):
    source_crs = CRS.from_epsg(4326)
    layer = Layer.from_data(Layer.GT_POINT, source_crs, (), ((1, WKB_MSC, ()),))

    style = (shared_datadir / "zero/red-circle.qml").read_text()

    img = save_img(render_vector(layer, style, extent, 1024, crs=crs), "vector")
    stat = image_stat(img)
    assert stat.green.max == stat.blue.max == 0, "Unexpected data in blue or green channel"
    assert stat.red.max == 255, "Red marker is missing"

    img_empty = save_img(render_vector(layer, style, extent_empty, 256, crs=crs), "raster")
    stat = image_stat(img_empty)
    assert stat.red.max == stat.green.max == stat.blue.max == 0, "Unexpected non-empty image"


def test_attribute_color(save_img, shared_datadir):
    data = shared_datadir / "landuse" / "landuse.geojson"
    layer = Layer.from_ogr(data)

    style = (shared_datadir / "landuse" / "landuse.qml").read_text()

    img = save_img(
        render_vector(
            layer,
            style,
            (4189314.0, 7505071.0, 4190452.0, 7506101.0),
        )
    )

    stat = image_stat(img)

    assert stat.red.max == 255, "Red polygon is missing"
    assert stat.green.max == 255, "Green polygon is missing"
    assert stat.blue.max == 0, "Blue band is not expected"


@pytest.mark.parametrize("with_schema", [False, True], ids=["without-schema", "with-schema"])
def test_legacy_polygon_style_after_reading_attributes(shared_datadir, with_schema):
    data = shared_datadir / "landuse"
    extent = (4189314, 7505071, 4190452, 7506101)
    schema = (
        LayerSchema.vector(
            CRS.from_epsg(4326),
            Layer.GT_POLYGON,
            [("LANDUSE", Layer.FT_STRING), ("OSM_ID", Layer.FT_REAL)],
        )
        if with_schema
        else None
    )

    def render(*, read_attributes):
        # This QGIS 2 style has no layerGeometryType element.
        style = Style.from_file(data / "landuse.qml", layer_schema=schema)
        if read_attributes:
            assert style.used_attributes() == {"LANDUSE"}
        return render_vector(Layer.from_ogr(data / "landuse.geojson"), style, extent)

    expected = render(read_attributes=False)
    stat = image_stat(expected)
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 255, 0)
    assert render(read_attributes=True).tobytes() == expected.tobytes()


def test_style_25d(save_img, shared_datadir):
    data = shared_datadir / "poly.geojson"
    layer = Layer.from_ogr(data)

    style = (shared_datadir / "25d" / "poly_25d.qml").read_text()

    img = save_img(render_vector(layer, style, (-10, -10, 10, 10)))

    stat = image_stat(img)

    assert stat.red.max == 255, "Shadow is missing"
    assert stat.blue.max == 255, "Roof is missing"
    assert stat.green.max == approx(255, abs=1), "Walls are missing"


@pytest.mark.parametrize(
    "layer",
    (
        pytest.param("diagram/industries.geojson", id="industries"),
        pytest.param("diagram/industries-copy.geojson", id="industries-copy"),
    ),
)
def test_diagram(layer, save_img, shared_datadir):
    style = Style.from_file(shared_datadir / "diagram" / "industries.qml")
    layer = Layer.from_ogr(shared_datadir / layer)

    img = save_img(
        render_vector(
            layer, style, (33.86681, 45.05880, 33.86878, 45.06046), crs=CRS.from_epsg(4326)
        )
    )

    assert img.getpixel((70, 138)) == (254, 221, 74, 255)
    assert img.getpixel((111, 135)) == (41, 187, 255, 255)
    assert img.getpixel((96, 173)) == (204, 97, 20, 255)

    # layer = Layer.from_data(
    #     Layer.GT_POINT, CRS.from_epsg(4326), (
    #         ('zern', Layer.FT_INTEGER),
    #         ('ovosch', Layer.FT_INTEGER),
    #         ('sad', Layer.FT_INTEGER),
    #         ('vinograd', Layer.FT_INTEGER),
    #         ('efir', Layer.FT_INTEGER),
    #         ('skotovod', Layer.FT_INTEGER),
    #         ('svinovod', Layer.FT_INTEGER),
    #         ('svinovod', Layer.FT_INTEGER),
    #         ('total', Layer.FT_INTEGER),
    #     ), (
    #         (1, WKB_POINT_00, (1, 1, 1, 1, 0, 0, 0, 0, 4)),
    #     )
    # )

    # img = render_vector(layer, style, EXTENT_ONE, crs=CRS.from_epsg(3857))
    # img.save('share/from_data.png')

    # layer = Layer.from_ogr(shared_datadir / 'diagram' / 'ind.geojson')
    # img = render_vector(layer, style, EXTENT_ONE, crs=CRS.from_epsg(3857))
    # img.save('share/from_ogr.png')


def test_histogram(save_img, shared_datadir):
    layer = Layer.from_ogr(shared_datadir / "diagram/histogram.geojson")
    style = Style.from_file(shared_datadir / "diagram/histogram.qml")

    img = save_img(render_vector(layer, style, (-1403194, 8779009, 998762, 10924138)))
    stat = image_stat(img)

    assert stat.blue.max == 255, "Polygon is missing"
    assert stat.red.max == 255, "First histogram value is missing"
    assert stat.green.max == 255, "Second histogram value is missing"


def test_gradient(save_img, shared_datadir):
    style = Style.from_file(shared_datadir / "gradient.qml")
    layer = Layer.from_ogr(shared_datadir / "landuse/landuse.geojson")

    img = save_img(render_vector(layer, style, (4189625, 7505162, 4190004, 7506081)))
    stat = image_stat(img)

    assert stat.red.max == 255, "First colour is missing"
    assert stat.green.max == 255, "Middle colour is missing"
    assert stat.blue.max == 255, "Last colour is missing"


@pytest.mark.parametrize(
    "style_file",
    (
        "rounds_310.qml",
        "rounds_334.qml",
    ),
)
def test_raster(style_file, shared_datadir):
    layer = Layer.from_gdal(shared_datadir / "raster" / "rounds.tif")
    style = Style.from_file(shared_datadir / "raster" / style_file)

    img = render_raster(layer, style, (251440.0, 5977974.0, 1978853.0, 7505647.0))
    stat = image_stat(img)
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 0, 0), "Red colour missing"

    img = render_raster(layer, style, (3848936.0, 5977974.0, 5503915.0, 7505647.0))
    stat = image_stat(img)
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 255, 0), "Green colour missing"

    img = render_raster(layer, style, (251440.0, 2556073.0, 1978853.0, 4158374.0))
    stat = image_stat(img)
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 0, 255), "Blue colour missing"

    img = render_raster(layer, style, (3848936.0, 2556073.0, 5503915.0, 4158374.0))
    stat = image_stat(img)
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 0, 0), "Black colour missing"


def test_raster_layer_vector_style(shared_datadir):
    layer = Layer.from_gdal(shared_datadir / "raster" / "rounds.tif")
    style = Style.from_file(shared_datadir / "point-style.qml")

    mreq = MapRequest()
    with pytest.raises(StyleTypeMismatch):
        mreq.add_layer(layer, style)


def test_vector_layer_raster_style(shared_datadir):
    layer = Layer.from_ogr(shared_datadir / "poly.geojson")
    style = Style.from_file(shared_datadir / "raster" / "rounds.qml")

    mreq = MapRequest()
    with pytest.raises(StyleTypeMismatch):
        mreq.add_layer(layer, style)


@pytest.mark.parametrize(
    "data, color",
    [
        pytest.param(data, color, id=f"{data}-{color}")
        for data, color in product(
            ["zero/data.geojson", "line.geojson", "poly.geojson"],
            (
                (0, 0, 0, 0),
                (0, 0, 0, 255),
                (70, 180, 150, 255),
                (42, 24, 33, 180),
            ),
        )
    ],
)
def test_vector_default_style(data, color, save_img, shared_datadir):
    data = shared_datadir / data
    style = Style.from_defaults(color=color)

    size = 64

    # QGIS uses length units (not pixels!) for line styles by default. For 96
    # dpi (default) antialiasing blurs lines and there are no solid filled
    # pixels there. That's why setting a higher resolution does the trick and
    # makes lines thicker.

    img = save_img(render_vector(data, style, EXTENT_ONE, size, dpi=600))
    pick_color = img.getpixel((size // 2, size // 2))

    for i, band in enumerate(("red", "green", "blue", "alpha")):
        assert approx(pick_color[i], abs=1) == color[i], f"{band.capitalize()} band value mismatch"


def test_raster_rgb_default_style(shared_datadir):
    layer = Layer.from_gdal(shared_datadir / "raster/rounds.tif")
    style = Style.from_defaults()

    stat = image_stat(render_raster(layer, style, (251440.0, 5977974.0, 1978853.0, 7505647.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 0, 0), "Red colour missing"

    stat = image_stat(render_raster(layer, style, (3848936.0, 5977974.0, 5503915.0, 7505647.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 255, 0), "Green colour missing"

    stat = image_stat(render_raster(layer, style, (251440.0, 2556073.0, 1978853.0, 4158374.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 0, 255), "Blue colour missing"

    stat = image_stat(render_raster(layer, style, (3848936.0, 2556073.0, 5503915.0, 4158374.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 0, 0), "Black colour missing"


def test_raster_rgb_inverted_style(shared_datadir):
    layer = Layer.from_gdal(shared_datadir / "raster/rounds.tif")
    style = Style.from_file(shared_datadir / "raster/inverted.qml")

    stat = image_stat(render_raster(layer, style, (251440.0, 5977974.0, 1978853.0, 7505647.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (0, 255, 255), "Cyan colour missing"

    stat = image_stat(render_raster(layer, style, (3848936.0, 5977974.0, 5503915.0, 7505647.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 0, 255), "Magenta colour missing"

    stat = image_stat(render_raster(layer, style, (251440.0, 2556073.0, 1978853.0, 4158374.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 255, 0), "Yellow colour missing"

    stat = image_stat(render_raster(layer, style, (3848936.0, 2556073.0, 5503915.0, 4158374.0)))
    assert (stat.red.max, stat.green.max, stat.blue.max) == (255, 255, 255), "White colour missing"


def test_raster_dem_default_style(save_img, shared_datadir):
    layer = Layer.from_gdal(shared_datadir / "raster/sochi-aster-dem.tif")
    style = Style.from_defaults()

    img = save_img(render_raster(layer, style, (40.0, 43.0, 41.0, 44.0), crs=CRS.from_epsg(4326)))
    stat = image_stat(img)

    assert stat.alpha.min == stat.alpha.max == 255
    assert stat.red.min == stat.green.min == stat.blue.min, "Bands min not equal"
    assert stat.red.max == stat.green.max == stat.blue.max, "Bands max not equal"

    assert approx(stat.red.mean) == approx(stat.green.mean) == approx(stat.blue.mean)


def test_label_variables(save_img, shared_datadir):
    layer = Layer.from_ogr(shared_datadir / "zero/data.geojson")
    style = Style.from_file(shared_datadir / "zero/label/variables.qml")

    img = save_img(render_vector(layer, style, EXTENT_ONE))

    stat = image_stat(img)

    assert stat.blue.max == 255, "Point is missing"
    assert stat.green.max == 255, "Map scale or unit is wrong"


@Issues.WRONG_FIDS
def test_fid_variable(save_img, shared_datadir):
    style = Style.from_file(shared_datadir / "zero/fid-is-5.qml")
    crs = CRS.from_epsg(3857)
    feature = (5, WKB_POINT_00, ())
    layer = Layer.from_data(Layer.GT_POINT, crs, (), (feature,))

    img = save_img(render_vector(layer, style, EXTENT_ONE))
    stat = image_stat(img)

    assert stat.green.max == 255, "Wrong colour from @id"


@pytest.mark.parametrize(
    "qml, resolve",
    [
        pytest.param("zero/label/marker-svg.qml", ["marker.svg"], id="svg"),
        pytest.param("zero/label/marker-symbol-svg.qml", ["marker.svg"], id="symbol_svg"),
        pytest.param("zero/label/marker-symbol-embedded.qml", None, id="symbol_embedded"),
        pytest.param(
            "zero/label/marker-absolute.qml", ["/abs/marker.svg", "/abs/marker.svg"], id="absolute"
        ),
    ],
)
def test_label_marker(qml, resolve, save_img, shared_datadir):
    layer = shared_datadir / "zero/data.geojson"
    style = (shared_datadir / qml).read_text()
    marker_green = str((shared_datadir / "marker-green/marker.svg").resolve())

    resolved = []

    def _resolver(source):
        resolved.append(source)
        return marker_green

    img = save_img(render_vector(layer, style, EXTENT_ONE, svg_resolver=_resolver))

    if resolve is not None:
        assert resolve == resolved, "Marker isn't resolved"

    stat = image_stat(img)

    assert stat.red.max == 255, "Point is missing"
    assert stat.green.max == 255, "Label marker is missing"


def test_calc_area(save_img, shared_datadir):
    data = shared_datadir / "rough_australia.geojson"
    layer = Layer.from_ogr(data)

    style = (shared_datadir / "calc" / "area.qml").read_text()

    img = save_img(render_vector(layer, style, (11937420, -5671831, 17643191, -932509)))

    stat = image_stat(img)

    assert stat.alpha.max > 0, "Layer is missing"
    assert (stat.red.max, stat.green.max, stat.blue.max) == (64, 255, 64)


@pytest.mark.parametrize(
    "layer_name, style_name, extent",
    (
        ("asc.geojson", "asc-single.qml", (0.0, 8.0, 24.0, 16.0)),
        ("asc.geojson", "asc-categorized.qml", (0.0, 8.0, 24.0, 16.0)),
        ("desc.geojson", "desc-single.qml", (0.0, 0.0, 24.0, 8.0)),
        ("desc.geojson", "desc-categorized.qml", (0.0, 0.0, 24.0, 8.0)),
    ),
)
def test_rendering_order(layer_name, style_name, extent, save_img, shared_datadir):
    def left_overlaps_right(image) -> bool:
        COLOR_CHECK_POINTS = ((105, 127), (176, 127))
        for point in COLOR_CHECK_POINTS:
            if not image.getpixel(point) == RED:
                return False
        return True

    crs = CRS.from_epsg(4326)

    layer = Layer.from_ogr(shared_datadir / "rendering-order" / layer_name)
    style: str = (shared_datadir / "rendering-order" / style_name).read_text()

    # Direct rendering order:

    image = save_img(render_vector(layer, style, extent, crs=crs))
    assert left_overlaps_right(image)

    # Inverted rendering order:

    inverted_style = (
        style.replace('asc="1"', 'asc="0"')
        if 'asc="1"' in style
        else style.replace('asc="0"', 'asc="1"')
    )
    inverted_image = save_img(
        render_vector(layer, inverted_style, extent, crs=crs), suffix="-inverted"
    )
    assert not left_overlaps_right(inverted_image)


@pytest.mark.parametrize(
    "style",
    (Style.from_defaults(), Style.from_defaults(random_seed=int(time.time()))),
)
def test_random_colors(style, save_img, shared_datadir):
    data = shared_datadir / "raster" / "paletted.tif"

    extent = (-5.0, -5.0, 85.0, 5.0)
    image_size = (8, 1)

    layer = Layer.from_gdal(data)
    img1 = save_img(render_raster(layer, style, extent, image_size), "1")

    # Reload layer:

    layer = Layer.from_gdal(data)
    img2 = save_img(render_raster(layer, style, extent, image_size), "2")

    assert image_stat(img1).alpha.max > 0 and image_stat(img2).alpha.max > 0, (
        "One of the layers is missing"
    )

    for i in range(8):
        assert img1.getpixel((i, 0)) == img2.getpixel((i, 0))


@pytest.mark.parametrize(
    "force_cached",
    [
        pytest.param(False, id="direct"),
        pytest.param(True, id="cached"),
    ],
)
def test_field_alias(force_cached, save_img, shared_datadir):
    layer = Layer.from_ogr(shared_datadir / "field-alias/data.geojson")
    style = Style.from_file(shared_datadir / "field-alias/alias-rule.qml")

    if force_cached:
        # Warm Style::mCachedTemporaryLayer so importToLayer reuses it via QgsMapLayerStyle.
        style.used_attributes()

    img = save_img(render_vector(layer, style, EXTENT_ONE))
    stat = image_stat(img)

    assert stat.green.max == 255, "Wrong point colour"


@pytest.mark.parametrize(
    "layer_file, style_file, expected",
    (
        (
            "point-cloud/point_cloud.copc.laz",
            None,
            (
                ((3, 1), (170, 170, 170, 255)),
                ((10, 15), (0, 170, 0, 255)),
                ((13, 13), (170, 85, 0, 255)),
                ((16, 16), (0, 170, 0, 255)),
                ((26, 21), (170, 85, 0, 255)),
                ((46, 20), (0, 170, 0, 255)),
            ),
        ),
        (
            "point-cloud/point_cloud.copc.laz",
            "point-cloud/point_cloud_extent.qml",
            (
                ((5, 3), (0, 0, 0, 0)),
                ((3, 0), (228, 26, 28, 255)),
            ),
        ),
        (
            "point-cloud/point_cloud.copc.laz",
            "point-cloud/point_cloud_classification.qml",
            (
                ((3, 1), (0, 0, 0, 0)),
                ((10, 15), (162, 88, 7, 255)),
                ((13, 13), (170, 85, 0, 255)),
                ((16, 16), (129, 105, 0, 255)),
                ((26, 21), (242, 97, 97, 255)),
                ((46, 20), (255, 85, 85, 255)),
            ),
        ),
        (
            "point-cloud/point_cloud.copc.laz",
            "point-cloud/point_cloud_intensity.qml",
            (
                ((3, 1), (0, 0, 0, 0)),
                ((5, 2), (163, 250, 62, 255)),
                ((14, 8), (198, 238, 52, 255)),
                ((15, 14), (248, 172, 53, 255)),
                ((13, 17), (69, 76, 168, 255)),
                ((15, 23), (100, 66, 85, 255)),
            ),
        ),
        (
            "point-cloud/point_cloud.copc.laz",
            "point-cloud/point_cloud_rgb.qml",
            (
                ((3, 1), (0, 0, 0, 0)),
                ((5, 2), (120, 0, 0, 255)),
                ((9, 6), (17, 0, 0, 255)),
                ((16, 13), (160, 0, 0, 255)),
                ((32, 23), (169, 0, 255, 255)),
                ((33, 25), (26, 0, 255, 255)),
                ((37, 27), (4, 0, 14, 255)),
            ),
        ),
    ),
)
def test_point_cloud(layer_file, style_file, expected, save_img, shared_datadir):
    layer = Layer.from_pdal(shared_datadir / layer_file)
    if style_file is not None:
        style = Style.from_file(shared_datadir / style_file)
    else:
        style = Style.from_defaults()

    req = MapRequest()
    req.set_dpi(96)
    req.set_crs(CRS.from_epsg(3857))

    req.add_layer(layer, style)

    img = save_img(to_pil(req.render_image((-9755262, 5142126, -9754217, 5143175), (256, 256))))
    stat = image_stat(img)

    assert stat.alpha.min == 0 and stat.alpha.max == 255

    for pixel, color in expected:
        assert img.getpixel(pixel) == color
