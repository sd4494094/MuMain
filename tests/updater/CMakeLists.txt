# This module also runs on its own, without configuring or building the C++ client.
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    cmake_minimum_required(VERSION 3.25)
    project(MuUpdaterTests NONE)
    enable_testing()
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    find_program(DOTNET_EXECUTABLE NAMES dotnet dotnet.exe REQUIRED)
endif()

if(NOT DOTNET_EXECUTABLE)
    message(STATUS "ClientUpdater tests require a host .NET 10 SDK")
    return()
endif()

get_filename_component(MU_UPDATER_ROOT "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
set(MU_UPDATER_BIN "${CMAKE_CURRENT_BINARY_DIR}/bin")
set(MU_UPDATER_FIXTURE_BIN "${CMAKE_CURRENT_BINARY_DIR}/fixture-bin")
add_test(NAME client_updater_build
    COMMAND "${DOTNET_EXECUTABLE}" build
        "${MU_UPDATER_ROOT}/tools/ClientUpdater/ClientUpdater.csproj"
        --configuration Release --nologo --output "${MU_UPDATER_BIN}")
set_tests_properties(client_updater_build PROPERTIES
    FIXTURES_SETUP client_updater_built TIMEOUT 120 LABELS updater)
add_test(NAME client_updater_fixture_build
    COMMAND "${DOTNET_EXECUTABLE}" build
        "${CMAKE_CURRENT_LIST_DIR}/fixture/ClientLaunchFixture.csproj"
        --configuration Release --nologo --output "${MU_UPDATER_FIXTURE_BIN}")
set_tests_properties(client_updater_fixture_build PROPERTIES
    FIXTURES_SETUP client_updater_fixture_built TIMEOUT 120 LABELS updater)
add_test(NAME client_updater_http
    COMMAND "${CMAKE_COMMAND}" -E env
        "DOTNET=${DOTNET_EXECUTABLE}"
        "CLIENT_UPDATER_DLL=${MU_UPDATER_BIN}/ClientUpdater.dll"
        "CLIENT_UPDATER_FIXTURE=${MU_UPDATER_FIXTURE_BIN}"
        "${Python3_EXECUTABLE}" "${MU_UPDATER_ROOT}/tests/test_client_updater.py")
set_tests_properties(client_updater_http PROPERTIES
    FIXTURES_REQUIRED "client_updater_built;client_updater_fixture_built" TIMEOUT 180 LABELS updater)
add_test(NAME client_updater_local
    COMMAND "${CMAKE_COMMAND}" -E env
        "DOTNET=${DOTNET_EXECUTABLE}"
        "CLIENT_UPDATER_DLL=${MU_UPDATER_BIN}/ClientUpdater.dll"
        "${Python3_EXECUTABLE}" "${MU_UPDATER_ROOT}/tests/test_client_updater_local.py")
set_tests_properties(client_updater_local PROPERTIES
    FIXTURES_REQUIRED client_updater_built TIMEOUT 90 LABELS updater)
