cmake_minimum_required(VERSION 3.20)
project(pixel C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_EXTENSIONS OFF)
add_compile_options(-Wall -Wextra -Werror)
include_directories(shared)
add_library(render firmware/graphics/frame.c firmware/effects/demo.c)
add_library(scheduler firmware/services/scheduler/app.c)
target_link_libraries(scheduler PUBLIC render)
if(CMAKE_CROSSCOMPILING)
  include(firmware/bsp/board.cmake)
  option(PIXEL_GPIO_VBUS "Ignore internal comparator and track PA9 via GPIO" OFF)
  if(PIXEL_GPIO_VBUS)
    add_compile_definitions(PIXEL_GPIO_VBUS)
  endif()
  option(USB_PRODUCTION "Require assigned VID and PID" OFF)
  if(USB_PRODUCTION)
    add_compile_definitions(USB_PRODUCTION)
  endif()
  foreach(setting USB_VID USB_PID USB_MAX_MA PIXEL_SYSCLK_MHZ)
    if(DEFINED ${setting})
      add_compile_definitions(${setting}=${${setting}})
    endif()
  endforeach()
  add_executable(pixel.elf firmware/startup/reset.c firmware/application/main.c)
  target_link_libraries(pixel.elf PRIVATE board scheduler gcc)
  set(ld "${CMAKE_SOURCE_DIR}/firmware/linker/reva.ld")
  set(PIXEL_MODULES "" CACHE STRING "Semicolon-separated B/C/D/E source files")
  if(PIXEL_MODULES)
    target_sources(pixel.elf PRIVATE ${PIXEL_MODULES})
    target_compile_definitions(pixel.elf PRIVATE PIXEL_INTEGRATED)
    target_link_libraries(pixel.elf PRIVATE render c gcc)
  endif()
  add_executable(bootloader.elf firmware/bootloader/boot.c)
  target_include_directories(bootloader.elf PRIVATE shared firmware/bootloader)
  target_link_libraries(bootloader.elf PRIVATE gcc)
  set(boot_ld "${CMAKE_SOURCE_DIR}/firmware/bootloader/boot.ld")
  set_property(TARGET bootloader.elf PROPERTY LINK_DEPENDS "${boot_ld}")
  target_link_options(bootloader.elf PRIVATE -nostdlib "-T${boot_ld}" -Wl,-Map=bootloader.map)
  add_custom_command(TARGET bootloader.elf POST_BUILD COMMAND arm-none-eabi-objcopy -O binary bootloader.elf bootloader.bin)
  function(add_pixel_firmware name)
    cmake_parse_arguments(FW "NO_BENCH;LTO" "" "SOURCES;DEFINES" ${ARGN})
    set(FW_BENCH_SRC "")
    set(FW_BENCH_DEF "")
    if(NOT FW_NO_BENCH)
      set(FW_BENCH_SRC firmware/services/usb/usb_bench.c)
      set(FW_BENCH_DEF PIXEL_USB_BENCH)
    endif()
    add_executable(${name}.elf
      firmware/startup/reset.c
      firmware/application/main.c
      firmware/drivers/is31/is31.c
      firmware/services/usb/usb_cdc.c
      ${FW_BENCH_SRC}
      firmware/services/ota/ota.c
      firmware/services/protocol/protocol_v1.c
      firmware/effects/registry.c
      firmware/services/scheduler/app.c
      ${FW_SOURCES})
    target_compile_definitions(${name}.elf PRIVATE PIXEL_INTEGRATED ${FW_BENCH_DEF} ${FW_DEFINES})
    target_link_libraries(${name}.elf PRIVATE board render c gcc)
    if(FW_LTO)
      target_compile_options(${name}.elf PRIVATE -flto)
      target_link_options(${name}.elf PRIVATE -flto)
    endif()
    target_link_options(${name}.elf PRIVATE -nostdlib "-T${ld}" "-Wl,-Map=${name}.map")
    set_property(TARGET ${name}.elf PROPERTY LINK_DEPENDS "${ld}")
    add_custom_command(TARGET ${name}.elf POST_BUILD COMMAND arm-none-eabi-objcopy -O binary ${name}.elf ${name}.bin)
  endfunction()

  add_pixel_firmware(bench)
  add_pixel_firmware(matrix SOURCES firmware/effects/matrix.c DEFINES PIXEL_BOOT_MATRIX)
  add_pixel_firmware(fireplace SOURCES firmware/effects/fireplace.c firmware/effects/fx_util.c DEFINES PIXEL_BOOT_FIREPLACE)
  add_pixel_firmware(effects
    NO_BENCH LTO
    SOURCES
      firmware/effects/fx_util.c
      firmware/effects/matrix.c
      firmware/effects/fireplace.c
      firmware/effects/aurora.c
      firmware/effects/plasma.c
      firmware/effects/lava.c
      firmware/effects/fireworks.c
      firmware/effects/charge_v2.c
      firmware/effects/flow.c
    DEFINES PIXEL_MULTI_EFFECT)
  add_executable(link_check.elf firmware/startup/reset.c firmware/application/main.c
    firmware/drivers/is31/is31.c firmware/services/usb/usb_cdc.c tests/app_ota/link_only.c)
  target_compile_definitions(link_check.elf PRIVATE PIXEL_INTEGRATED)
  target_link_libraries(link_check.elf PRIVATE board scheduler render c gcc)
  target_link_options(link_check.elf PRIVATE -nostdlib "-T${ld}")
  set_property(TARGET pixel.elf PROPERTY LINK_DEPENDS "${ld}")
  target_link_options(pixel.elf PRIVATE -nostdlib "-T${ld}" -Wl,-Map=pixel.map)
  add_custom_command(TARGET pixel.elf POST_BUILD COMMAND arm-none-eabi-objcopy -O binary pixel.elf pixel.bin)
else()
  enable_testing()
  add_executable(schedule_test tests/app_ota/scheduler.c)
  target_link_libraries(schedule_test PRIVATE scheduler)
  add_test(NAME scheduler COMMAND schedule_test)
  add_executable(sim host/simulator/main.c)
  target_link_libraries(sim PRIVATE render)
  add_executable(unit tests/unit/frame.c)
  target_link_libraries(unit PRIVATE render)
  add_test(NAME frame COMMAND unit)
endif()
