#-----------------------------------------------------------------------------
set(MODULE_NAME RetinaLayerSeg)

#-----------------------------------------------------------------------------
set(MODULE_PYTHON_SCRIPTS
  ${MODULE_NAME}.py
  RetinaLayerSegLib/__init__.py
  RetinaLayerSegLib/client.py
  RetinaLayerSegLib/layers.py
  RetinaLayerSegLib/report.py
  RetinaLayerSegLib/synthetic.py
  )

set(MODULE_PYTHON_RESOURCES
  Resources/Icons/${MODULE_NAME}.png
  )

#-----------------------------------------------------------------------------
slicerMacroBuildScriptedModule(
  NAME ${MODULE_NAME}
  SCRIPTS ${MODULE_PYTHON_SCRIPTS}
  RESOURCES ${MODULE_PYTHON_RESOURCES}
  WITH_GENERIC_TESTS
  )

#-----------------------------------------------------------------------------
if(BUILD_TESTING)
  # Register the test case defined in the module (RetinaLayerSegTest).
  slicer_add_python_unittest(SCRIPT ${MODULE_NAME}.py)
endif()
