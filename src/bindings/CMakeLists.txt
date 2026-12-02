################################################################################
#  Project:  NextGIS QGIS
#  Purpose:  CMake build scripts
#  Author:   Denis Ilyin, denis.ilyin@nextgis.com
################################################################################
#  Copyright (C) 2020-2023, NextGIS <info@nextgis.com>
#
#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program.  If not, see <http://www.gnu.org/licenses/>.
###############################################################################

set(PY_LIB_NAME _${PROJECT_NAME})

find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module)
# Let direct CMake builds find a pip-installed nanobind in the selected Python.
execute_process(
  COMMAND "${Python_EXECUTABLE}" -m nanobind --cmake_dir
  OUTPUT_VARIABLE NANOBIND_CMAKE_DIR
  OUTPUT_STRIP_TRAILING_WHITESPACE
  ERROR_QUIET
)
find_package(nanobind 3.1...<4 CONFIG REQUIRED HINTS "${NANOBIND_CMAKE_DIR}")

nanobind_add_module(${PY_LIB_NAME} pylib.cpp)
target_include_directories(${PY_LIB_NAME} PRIVATE ${QGIS_CORE_INCLUDE_DIRS})
target_link_libraries(${PY_LIB_NAME} PRIVATE ${LIB_NAME})

set(PYI_FILE "${CMAKE_CURRENT_BINARY_DIR}/${PY_LIB_NAME}.pyi")
set(TYPING_MARKER "${CMAKE_CURRENT_BINARY_DIR}/py.typed")
nanobind_add_stub(${PY_LIB_NAME}_stub
  MODULE ${PY_LIB_NAME}
  OUTPUT "${PYI_FILE}"
  MARKER_FILE "${TYPING_MARKER}"
  PYTHON_PATH "$<TARGET_FILE_DIR:${PY_LIB_NAME}>"
  DEPENDS ${PY_LIB_NAME}
)

if(NOT SKIP_INSTALL_LIBRARIES AND NOT SKIP_INSTALL_ALL)
  if(SKBUILD)
    # The wheel's staging directory is already the site-packages root.
    set(PYTHON_PACKAGE_DIR "${PROJECT_NAME}")
  else()
    if(NOT PYTHON_SITE_PACKAGES)
      execute_process(
        COMMAND "${Python_EXECUTABLE}" -c
          "import os, sysconfig; print(os.path.relpath(sysconfig.get_path('platlib'), sysconfig.get_path('data')))"
        OUTPUT_VARIABLE PYTHON_SITE_PACKAGES
        OUTPUT_STRIP_TRAILING_WHITESPACE
        COMMAND_ERROR_IS_FATAL ANY
      )
    endif()
    set(PYTHON_PACKAGE_DIR "${PYTHON_SITE_PACKAGES}/${PROJECT_NAME}")
  endif()

  install(TARGETS ${PY_LIB_NAME}
    LIBRARY DESTINATION "${PYTHON_PACKAGE_DIR}" COMPONENT python
    RUNTIME DESTINATION "${PYTHON_PACKAGE_DIR}" COMPONENT python
  )
  install(FILES "${PYI_FILE}" "${TYPING_MARKER}"
    DESTINATION "${PYTHON_PACKAGE_DIR}" COMPONENT python)
  if(NOT SKBUILD)
    install(FILES
      "${PROJECT_SOURCE_DIR}/qgis_headless/__init__.py"
      "${PROJECT_SOURCE_DIR}/qgis_headless/script.py"
      "${PROJECT_SOURCE_DIR}/qgis_headless/util.py"
      DESTINATION "${PYTHON_PACKAGE_DIR}" COMPONENT python
    )
  endif()
endif()
