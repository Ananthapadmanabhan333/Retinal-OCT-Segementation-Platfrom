cmake_minimum_required(VERSION 3.16.3...3.19.7 FATAL_ERROR)

project(RetinaLayerSeg)

#-----------------------------------------------------------------------------
# Extension meta-information (RESEARCH USE ONLY; not distributed via the Extensions Index)
set(EXTENSION_HOMEPAGE "https://example.invalid/rls")
set(EXTENSION_CATEGORY "Segmentation")
set(EXTENSION_CONTRIBUTORS "RLS engineering team")
set(EXTENSION_DESCRIPTION "Client for the RLS retinal layer segmentation server (OCT). Research use only.")
set(EXTENSION_ICONURL "")
set(EXTENSION_SCREENSHOTURLS "")
set(EXTENSION_DEPENDS "NA")

#-----------------------------------------------------------------------------
find_package(Slicer REQUIRED)
include(${Slicer_USE_FILE})

#-----------------------------------------------------------------------------
add_subdirectory(RetinaLayerSeg)

#-----------------------------------------------------------------------------
include(${Slicer_EXTENSION_GENERATE_CONFIG})
include(${Slicer_EXTENSION_CPACK})
