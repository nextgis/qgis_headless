/******************************************************************************
*  Project: NextGIS GIS libraries
*  Purpose: NextGIS headless renderer
*  Author:  Denis Ilyin, denis.ilyin@nextgis.com
*******************************************************************************
*  Copyright (C) 2020 NextGIS, info@nextgis.ru
*
*   This program is free software: you can redistribute it and/or modify
*   it under the terms of the GNU General Public License as published by
*   the Free Software Foundation, either version 3 of the License, or
*   (at your option) any later version.
*   This program is distributed in the hope that it will be useful,
*   but WITHOUT ANY WARRANTY; without even the implied warranty of
*   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
*   GNU General Public License for more details.
*
*   You should have received a copy of the GNU General Public License
*   along with this program.  If not, see <http://www.gnu.org/licenses/>.
******************************************************************************/

#include <nanobind/nanobind.h>
#include <nanobind/stl/function.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/set.h>
#include <nanobind/stl/shared_ptr.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <lib.h>
#include <exceptions.h>
#include <utils.h>

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>

namespace nb = nanobind;

// Preserve the existing std::string inputs, including binary WKB and UTF-8
// text supplied as bytes or bytearray. Nanobind's default accepts only str.
namespace nanobind::detail
{
  template<> struct type_caster<std::string>
  {
      NB_TYPE_CASTER( std::string, io_name( "str | bytes | bytearray", "str" ) )

      bool from_python( handle source, uint32_t, cleanup_list * ) noexcept
      {
        Py_ssize_t size;
        const char *data;
        if ( PyBytes_Check( source.ptr() ) )
        {
          size = PyBytes_GET_SIZE( source.ptr() );
          data = PyBytes_AS_STRING( source.ptr() );
        }
        else if ( PyByteArray_Check( source.ptr() ) )
        {
          size = PyByteArray_GET_SIZE( source.ptr() );
          data = PyByteArray_AS_STRING( source.ptr() );
        }
        else if ( PyUnicode_Check( source.ptr() ) )
        {
          data = PyUnicode_AsUTF8AndSize( source.ptr(), &size );
          if ( !data )
          {
            PyErr_Clear();
            return false;
          }
        }
        else
        {
          return false;
        }

        value.assign( data, size );
        return true;
      }

      static handle from_cpp( const std::string &value, rv_policy, cleanup_list * ) noexcept
      {
        return PyUnicode_FromStringAndSize( value.data(), value.size() );
      }
  };
} //namespace nanobind::detail

namespace
{
  template<typename Enum> nb::enum_<Enum> scopedEnum( nb::handle scope, const char *name )
  {
    // Keep int(e) and operator.index(e) without making distinct enums or
    // integers compare equal to each other as they would with IntEnum.
    auto value = []( Enum e ) { return static_cast<std::underlying_type_t<Enum>>( e ); };
    nb::enum_<Enum> result( scope, name );
    result.def( "__int__", value ).def( "__index__", value );
    return result;
  }

  template<typename T> int getReadOnlyBuffer( PyObject *self, Py_buffer *view, int flags )
  {
    if ( !nb::inst_ready( self ) )
    {
      PyErr_SetString( PyExc_BufferError, "The buffer owner has not been initialized" );
      return -1;
    }

    const auto *owner = nb::inst_ptr<T>( self );
    const auto size = owner->size();
    if ( size > PY_SSIZE_T_MAX )
    {
      PyErr_SetString( PyExc_OverflowError, "Buffer size exceeds Py_ssize_t" );
      return -1;
    }
    const void *data = size == 0 ? static_cast<const void *>( "" ) : owner->data();
    return PyBuffer_FillInfo( view, self, const_cast<void *>( data ), static_cast<Py_ssize_t>( size ), 1, flags );
  }

  template<typename T> const PyType_Slot readOnlyBufferSlots[]
    = { { Py_bf_getbuffer, reinterpret_cast<void *>( getReadOnlyBuffer<T> ) }, { 0, nullptr } };

  template<typename T> nb::memoryview toBytes( nb::pointer_and_handle<T> owner )
  {
    // The buffer protocol retains the exporter for the lifetime of all views,
    // including slices that outlive the original memoryview.
    return nb::memoryview( owner.h );
  }

  // The resolver receives str from C++; its return value uses the input caster.
  using SvgResolver = std::optional<nb::typed<nb::callable, std::string( nb::str )>>;

  HeadlessRender::SvgResolverCallback svgCallback( const SvgResolver &resolver )
  {
    return resolver ? nb::cast<HeadlessRender::SvgResolverCallback>( *resolver ) : nullptr;
  }
} // namespace

NB_MODULE( _qgis_headless, m )
{
  scopedEnum<HeadlessRender::LogLevel>( m, "LogLevel" )
    .value( "DEBUG", HeadlessRender::LogLevel::Debug )
    .value( "INFO", HeadlessRender::LogLevel::Info )
    .value( "WARNING", HeadlessRender::LogLevel::Warning )
    .value( "CRITICAL", HeadlessRender::LogLevel::Critical )
    .export_values();

  // Translators are tried in reverse registration order, so register base
  // exceptions before their derived exceptions.
  nb::exception<HeadlessRender::QgisHeadlessError> qgisHeadlessError( m, "QgisHeadlessError" );
  nb::exception<HeadlessRender::StyleValidationError>
    styleValidationError( m, "StyleValidationError", qgisHeadlessError );
  nb::exception<HeadlessRender::StyleTypeMismatch>( m, "StyleTypeMismatch", styleValidationError );
  nb::exception<HeadlessRender::InvalidLayerSource>( m, "InvalidLayerSource", qgisHeadlessError );
  nb::exception<HeadlessRender::InvalidCRSError>( m, "InvalidCRSError", qgisHeadlessError );

  nb::class_<HeadlessRender::CRS>( m, "CRS" )
    .def( nb::init<>() )
    .def_static( "from_epsg", &HeadlessRender::CRS::fromEPSG, nb::arg( "epsg" ) )
    .def_static( "from_wkt", &HeadlessRender::CRS::fromWkt, nb::arg( "wkt" ) );

  nb::class_<HeadlessRender::Layer> layer( m, "Layer" );

  scopedEnum<HeadlessRender::LayerGeometryType>( layer, "GeometryType" )
    .value( "GT_POINT", HeadlessRender::LayerGeometryType::Point )
    .value( "GT_LINESTRING", HeadlessRender::LayerGeometryType::LineString )
    .value( "GT_POLYGON", HeadlessRender::LayerGeometryType::Polygon )
    .value( "GT_MULTIPOINT", HeadlessRender::LayerGeometryType::MultiPoint )
    .value( "GT_MULTILINESTRING", HeadlessRender::LayerGeometryType::MultiLineString )
    .value( "GT_MULTIPOLYGON", HeadlessRender::LayerGeometryType::MultiPolygon )
    .value( "GT_POINTZ", HeadlessRender::LayerGeometryType::PointZ )
    .value( "GT_LINESTRINGZ", HeadlessRender::LayerGeometryType::LineStringZ )
    .value( "GT_POLYGONZ", HeadlessRender::LayerGeometryType::PolygonZ )
    .value( "GT_MULTIPOINTZ", HeadlessRender::LayerGeometryType::MultiPointZ )
    .value( "GT_MULTILINESTRINGZ", HeadlessRender::LayerGeometryType::MultiLineStringZ )
    .value( "GT_MULTIPOLYGONZ", HeadlessRender::LayerGeometryType::MultiPolygonZ )
    .value( "GT_NULL", HeadlessRender::LayerGeometryType::Null )
    .value( "GT_UNKNOWN", HeadlessRender::LayerGeometryType::Unknown )
    .export_values();

  scopedEnum<HeadlessRender::LayerAttributeType>( layer, "AttributeType" )
    .value( "FT_INTEGER", HeadlessRender::LayerAttributeType::Integer )
    .value( "FT_REAL", HeadlessRender::LayerAttributeType::Real )
    .value( "FT_STRING", HeadlessRender::LayerAttributeType::String )
    .value( "FT_DATE", HeadlessRender::LayerAttributeType::Date )
    .value( "FT_TIME", HeadlessRender::LayerAttributeType::Time )
    .value( "FT_DATETIME", HeadlessRender::LayerAttributeType::DateTime )
    .value( "FT_INTEGER64", HeadlessRender::LayerAttributeType::Integer64 )
    .value( "FT_BOOLEAN", HeadlessRender::LayerAttributeType::Boolean )
    .value( "FT_JSON", HeadlessRender::LayerAttributeType::JSON )
    .export_values();

  scopedEnum<HeadlessRender::DataType>( m, "LayerType" )
    .value( "LT_VECTOR", HeadlessRender::DataType::Vector )
    .value( "LT_RASTER", HeadlessRender::DataType::Raster )
    .value( "LT_UNKNOWN", HeadlessRender::DataType::Unknown )
    .export_values();

  layer
    .def_static(
      "from_ogr",
      []( nb::handle uri ) {
        return HeadlessRender::Layer::fromOgr( nb::cast<std::string>( nb::str( uri ) ) );
      },
      nb::arg( "uri" ).none()
    )
    .def_static(
      "from_gdal",
      []( nb::handle uri ) {
        return HeadlessRender::Layer::fromGdal( nb::cast<std::string>( nb::str( uri ) ) );
      },
      nb::arg( "uri" ).none()
    )
    .def_static(
      "from_data",
      []( HeadlessRender::LayerGeometryType geometryType, const HeadlessRender::CRS &crs, const nb::tuple &attrTypes, const nb::tuple &features ) {
        QVector<QPair<QString, HeadlessRender::LayerAttributeType>> attributeTypes;
        QVector<HeadlessRender::Layer::FeatureData> featureData;

        for ( const auto &it : attrTypes )
        {
          const auto attr = nb::cast<nb::tuple>( it );
          attributeTypes.append(
            qMakePair( QString::fromStdString( nb::cast<std::string>( attr[0] ) ), nb::cast<HeadlessRender::LayerAttributeType>( attr[1], false ) )
          );
        }

        for ( const auto &it : features )
        {
          HeadlessRender::Layer::FeatureData feature;

          const auto feat = nb::cast<nb::tuple>( it );

          feature.id = nb::cast<qint64>( feat[0] );
          feature.wkb = nb::cast<std::string>( feat[1] );


          int idx = 0;
          for ( const auto &attr : nb::borrow<nb::object>( feat[2] ) )
          {
            HeadlessRender::LayerAttributeType attrType = attributeTypes[idx++].second;

            if ( attr.is_none() )
            {
              feature.attributes.append(
                QVariant( HeadlessRender::layerAttributeTypetoQVariantType( attrType ) )
              );
              continue;
            }

            switch ( attrType )
            {
              case HeadlessRender::LayerAttributeType::Integer:
                feature.attributes.append( nb::cast<int>( attr ) );
                break;
              case HeadlessRender::LayerAttributeType::Real:
                feature.attributes.append( nb::cast<double>( attr ) );
                break;
              case HeadlessRender::LayerAttributeType::String:
                feature.attributes.append( QString::fromStdString( nb::cast<std::string>( attr ) ) );
                break;
              case HeadlessRender::LayerAttributeType::Date:
              {
                const auto params = nb::cast<nb::tuple>( attr );
                int y = nb::cast<int>( params[0] );
                int m = nb::cast<int>( params[1] );
                int d = nb::cast<int>( params[2] );
                feature.attributes.append( QDate( y, m, d ) );
                break;
              }
              case HeadlessRender::LayerAttributeType::Time:
              {
                const auto params = nb::cast<nb::tuple>( attr );
                int h = nb::cast<int>( params[0] );
                int m = nb::cast<int>( params[1] );
                int s = nb::cast<int>( params[2] );
                feature.attributes.append( QTime( h, m, s ) );
                break;
              }
              case HeadlessRender::LayerAttributeType::DateTime:
              {
                const auto params = nb::cast<nb::tuple>( attr );

                int year = nb::cast<int>( params[0] );
                int month = nb::cast<int>( params[1] );
                int day = nb::cast<int>( params[2] );
                int hour = nb::cast<int>( params[3] );
                int min = nb::cast<int>( params[4] );
                int sec = nb::cast<int>( params[5] );

                QDateTime datetime;
                datetime.setDate( QDate( year, month, day ) );
                datetime.setTime( QTime( hour, min, sec ) );

                feature.attributes.append( datetime );
                break;
              }
              case HeadlessRender::LayerAttributeType::Integer64:
                feature.attributes.append( nb::cast<qint64>( attr ) );
                break;
              case HeadlessRender::LayerAttributeType::Boolean:
                feature.attributes.append( nb::bool_( attr ).is( nb::bool_( true ) ) );
                break;
              case HeadlessRender::LayerAttributeType::JSON:
              {
                const QString jsonStr = QString::fromStdString( nb::cast<std::string>( attr ) );
                const QJsonDocument doc = QJsonDocument::fromJson( jsonStr.toUtf8() );
                if ( doc.isObject() )
                  feature.attributes.append( doc.object().toVariantMap() );
                else
                  // Only JSON objects are supported, append an empty QVariantMap for other types
                  feature.attributes.append(
                    QVariant( HeadlessRender::layerAttributeTypetoQVariantType( attrType ) )
                  );
                break;
              }
            }
          }

          featureData.append( feature );
        }

        return HeadlessRender::Layer::fromData( geometryType, crs, attributeTypes, featureData );
      },
      nb::arg( "geometry_type" ).noconvert(), nb::arg( "crs" ), nb::arg( "attribute_types" ),
      nb::arg( "features" )
    );

  nb::class_<
    HeadlessRender::
      Image>( m, "Image", nb::is_weak_referenceable(), nb::type_slots( readOnlyBufferSlots<HeadlessRender::Image> ) )
    .def( "size", &HeadlessRender::Image::sizeWidthHeight )
    .def( "to_bytes", &toBytes<HeadlessRender::Image> );

  scopedEnum<HeadlessRender::StyleFormat>( m, "StyleFormat" )
    .value( "QML", HeadlessRender::StyleFormat::QML )
    .value( "SLD", HeadlessRender::StyleFormat::SLD );
  m.attr( "SF_QML" ) = m.attr( "StyleFormat" ).attr( "QML" );
  m.attr( "SF_SLD" ) = m.attr( "StyleFormat" ).attr( "SLD" );

  nb::class_<HeadlessRender::Style>( m, "Style" )
    .def_static(
      "from_string",
      [](
        const std::string &string, const SvgResolver &resolver,
        HeadlessRender::LayerGeometryType layerGeometryType, HeadlessRender::DataType layerType,
        HeadlessRender::StyleFormat format
      ) {
        return HeadlessRender::Style::
          fromString( string, svgCallback( resolver ), layerGeometryType, layerType, format );
      },
      nb::arg( "string" ), nb::arg( "svg_resolver" ) = nb::none(),
      nb::arg( "layer_geometry_type" ).noconvert() = HeadlessRender::LayerGeometryType::Unknown,
      nb::arg( "layer_type" ).noconvert() = HeadlessRender::DataType::Unknown,
      nb::arg( "format" ).noconvert() = HeadlessRender::StyleFormat::QML
    )
    .def_static(
      "from_file",
      [](
        nb::handle filePath, const SvgResolver &resolver,
        HeadlessRender::LayerGeometryType layerGeometryType, HeadlessRender::DataType layerType,
        HeadlessRender::StyleFormat format
      ) {
        return HeadlessRender::Style::
          fromFile( nb::cast<std::string>( nb::str( filePath ) ), svgCallback( resolver ), layerGeometryType, layerType, format );
      },
      nb::arg( "file_path" ).none(), nb::arg( "svg_resolver" ) = nb::none(),
      nb::arg( "layer_geometry_type" ).noconvert() = HeadlessRender::LayerGeometryType::Unknown,
      nb::arg( "layer_type" ).noconvert() = HeadlessRender::DataType::Unknown,
      nb::arg( "format" ).noconvert() = HeadlessRender::StyleFormat::QML
    )
    .def(
      "used_attributes",
      []( const HeadlessRender::Style &style ) -> std::optional<std::set<std::string>> {
        const auto &result = style.usedAttributes();
        if ( result.first )
          return result.second;
        else
          return std::optional<std::set<std::string>>();
      }
    )
    .def(
      "scale_range",
      []( const HeadlessRender::Style &style ) {
        const auto &result = style.scaleRange();
        auto scale = []( double value ) -> std::optional<double> {
          return value > 0 ? std::optional<double>( value ) : std::nullopt;
        };
        return std::make_pair( scale( result[0] ), scale( result[1] ) );
      }
    )
    .def_static(
      "from_defaults",
      [](
        const std::optional<nb::tuple> &color,
        HeadlessRender::LayerGeometryType layer_geometry_type, HeadlessRender::DataType layer_type,
        HeadlessRender::RandomColorGenerator::SeedType random_seed
      ) {
        QColor qcolor;
        if ( color.has_value() )
        {
          const nb::tuple &colorTuple = color.value();
          int r = nb::cast<int>( colorTuple[0] );
          int g = nb::cast<int>( colorTuple[1] );
          int b = nb::cast<int>( colorTuple[2] );
          int a = nb::cast<int>( colorTuple[3] );

          qcolor = { r, g, b, a };
        }
        return HeadlessRender::Style::fromDefaults( qcolor, layer_geometry_type, layer_type, random_seed );
      },
      nb::arg( "color" ) = nb::none(),
      nb::arg( "layer_geometry_type" ).noconvert() = HeadlessRender::LayerGeometryType::Unknown,
      nb::arg( "layer_type" ).noconvert() = HeadlessRender::DataType::Unknown,
      nb::arg( "random_seed" ) = 0
    )
    .def(
      "to_string",
      []( const HeadlessRender::Style &style, const HeadlessRender::StyleFormat format ) {
        return style.exportToString( format ).toStdString();
      },
      nb::arg( "format" ).noconvert() = HeadlessRender::StyleFormat::QML
    );

  nb::class_<HeadlessRender::LegendSymbol>( m, "LegendSymbol" )
    .def( "icon", &HeadlessRender::LegendSymbol::icon )
    .def(
      "title",
      []( const HeadlessRender::LegendSymbol &legendSymbol ) -> std::optional<std::string> {
        const QString title = legendSymbol.title();
        if ( !legendSymbol.hasTitle() || !legendSymbol.hasCategory() && title.isEmpty() )
          return std::nullopt;
        else
          return title.toStdString();
      }
    )
    .def( "index", &HeadlessRender::LegendSymbol::index )
    .def(
      "render",
      []( const HeadlessRender::LegendSymbol &legendSymbol ) -> std::optional<bool> {
        switch ( legendSymbol.render() )
        {
          case HeadlessRender::SymbolRender::Checked:
            return true;
          case HeadlessRender::SymbolRender::Unchecked:
            return false;
          default:
            break;
        }
        return {};
      }
    )
    .def( "is_group", &HeadlessRender::LegendSymbol::isGroup )
    .def( "parent", &HeadlessRender::LegendSymbol::parent )
    .def( "raster_band", &HeadlessRender::LegendSymbol::rasterBand );

  nb::class_<
    HeadlessRender::
      RawData>( m, "RawData", nb::is_weak_referenceable(), nb::type_slots( readOnlyBufferSlots<HeadlessRender::RawData> ) )
    .def( nb::init<>() )
    .def( "size", &HeadlessRender::RawData::size )
    .def( "to_bytes", &toBytes<HeadlessRender::RawData> );

  nb::class_<HeadlessRender::Project>( m, "Project" )
    .def( nb::init<>() )
    .def_static(
      "from_file",
      []( nb::handle filename ) {
        return HeadlessRender::Project::fromFile( nb::cast<std::string>( nb::str( filename ) ) );
      },
      nb::arg( "filename" ).none()
    );

  nb::class_<HeadlessRender::MapRequest>( m, "MapRequest" )
    .def( nb::init<>() )
    .def( "set_dpi", &HeadlessRender::MapRequest::setDpi, nb::arg( "dpi" ) )
    .def( "set_crs", &HeadlessRender::MapRequest::setCrs, nb::arg( "crs" ) )
    .def( "add_layer", &HeadlessRender::MapRequest::addLayer, nb::arg( "layer" ), nb::arg( "style" ), nb::arg( "label" ) = "" )
    .def( "add_project", &HeadlessRender::MapRequest::addProject, nb::arg( "project" ) )
    .def(
      "render_image",
      [](
        HeadlessRender::MapRequest &mapRequest, const HeadlessRender::Extent &extent,
        const HeadlessRender::Size &size, const std::optional<nb::tuple> &symbols
      ) {
        if ( !symbols.has_value() )
          return mapRequest.renderImage( extent, size );

        HeadlessRender::RenderSymbols renderSymbols;
        for ( const auto &it : symbols.value() )
        {
          const auto layerRenderSymbols = nb::cast<nb::tuple>( it );
          HeadlessRender::SymbolIndexVector symbolIndexVector;
          for ( const auto &symbolIt : nb::cast<nb::tuple>( layerRenderSymbols[1] ) )
            symbolIndexVector.push_back( nb::cast<HeadlessRender::LegendSymbol::Index>( symbolIt ) );
          renderSymbols[nb::cast<HeadlessRender::LayerIndex>( layerRenderSymbols[0] )] = symbolIndexVector;
        }
        return mapRequest.renderImage( extent, size, renderSymbols );
      },
      nb::arg( "extent" ), nb::arg( "size" ), nb::kw_only(), nb::arg( "symbols" ) = nb::none()
    )
    .def( "render_legend", &HeadlessRender::MapRequest::renderLegend, nb::arg( "size" ) = HeadlessRender::Size() )
    .def( "export_pdf", &HeadlessRender::MapRequest::exportPdf, nb::arg( "filepath" ), nb::arg( "extent" ), nb::arg( "size" ) )
    .def(
      "legend_symbols", &HeadlessRender::MapRequest::legendSymbols, nb::arg( "index" ),
      nb::arg( "size" ) = HeadlessRender::Size(),
      nb::arg( "count" ) = HeadlessRender::DefaultRasterRenderSymbolCount
    );

  m.def(
    "init",
    []( const std::vector<std::string> &args ) {
      std::vector<char *> v;
      v.reserve( args.size() );
      for ( auto &s : args )
        v.push_back( const_cast<char *>( s.c_str() ) );
      return HeadlessRender::init( v.size(), v.data() );
    },
    "Library initialization", nb::arg( "args" )
  );

  m.def( "deinit", &HeadlessRender::deinit, "Library deinitialization" );

  m.def( "set_svg_paths", &HeadlessRender::setSvgPaths, "Set SVG search paths", nb::arg( "paths" ) );

  m.def( "get_svg_paths", &HeadlessRender::getSvgPaths, "Get SVG search paths" );

  m.def( "get_version", &HeadlessRender::getVersion, "Get library version" );

  m.def( "get_qgis_version", &HeadlessRender::getQGISVersion, "Get QGIS library version" );

  m.def( "get_qgis_version_int", &HeadlessRender::getQGISVersionInt, "Get QGIS library version (number)" );

  m.def(
    "set_logging_level", &HeadlessRender::setLoggingLevel, "Set logging level",
    nb::arg( "level" ).noconvert()
  );
}
