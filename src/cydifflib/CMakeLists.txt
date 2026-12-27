function(create_cython_target _name)
  if(EXISTS ${CMAKE_CURRENT_LIST_DIR}/${_name}.cxx)
    set(${_name}
        ${CMAKE_CURRENT_LIST_DIR}/${_name}.cxx
        PARENT_SCOPE)
  else()
    add_custom_command(
      OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/${_name}.cxx"
      MAIN_DEPENDENCY "${CMAKE_CURRENT_LIST_DIR}/${_name}.pyx"
      DEPENDS ${ARGN}
      VERBATIM
      COMMAND
        Python::Interpreter -m cython "${CMAKE_CURRENT_LIST_DIR}/${_name}.pyx"
        --cplus --output-file "${CMAKE_CURRENT_BINARY_DIR}/${_name}.cxx")

    set(${_name}
        ${CMAKE_CURRENT_BINARY_DIR}/${_name}.cxx
        PARENT_SCOPE)
  endif()
endfunction(create_cython_target)

function(rf_add_library name)
  python_add_library(${name} MODULE WITH_SOABI ${ARGN})
endfunction(rf_add_library)

create_cython_target(_difflib "${CMAKE_CURRENT_LIST_DIR}/_initialize.pxi")
rf_add_library(_difflib ${_difflib})
target_compile_features(_difflib PUBLIC cxx_std_11)
target_include_directories(_difflib PRIVATE ${CMAKE_CURRENT_LIST_DIR})
target_link_libraries(_difflib PRIVATE rapidfuzz::rapidfuzz)
install(TARGETS _difflib DESTINATION cydifflib/)
