cmake_minimum_required(VERSION 3.24)
project(CamaraImou LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
find_package(FFMPEG REQUIRED)
set(SHARED "${CMAKE_CURRENT_BINARY_DIR}/shared.inl")
file(DOWNLOAD
 "https://raw.githubusercontent.com/schellingb/UnityCapture/3ed54c325e0ad71afcf4f246c07e5e17b3d7f2d2/Source/shared.inl"
 "${SHARED}" TLS_VERIFY ON STATUS DOWNLOAD_STATUS)
list(GET DOWNLOAD_STATUS 0 DOWNLOAD_CODE)
if(NOT DOWNLOAD_CODE EQUAL 0)
 message(FATAL_ERROR "No se pudo descargar shared.inl de UnityCapture: ${DOWNLOAD_STATUS}")
endif()
add_executable(CamaraImou camara.cpp)
target_include_directories(CamaraImou PRIVATE ${FFMPEG_INCLUDE_DIRS} "${CMAKE_CURRENT_BINARY_DIR}")
target_link_directories(CamaraImou PRIVATE ${FFMPEG_LIBRARY_DIRS})
target_link_libraries(CamaraImou PRIVATE ${FFMPEG_LIBRARIES})
add_custom_command(TARGET CamaraImou POST_BUILD
 COMMAND ${CMAKE_COMMAND} -E copy_if_different
 "${CMAKE_CURRENT_SOURCE_DIR}/config.ini" "$<TARGET_FILE_DIR:CamaraImou>/config.ini")
