# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
# the engine with and without its silence skipping renders the same:
#   cmake -DSKIP=silence_test_skip -DNOSKIP=silence_test_noskip -DOUT=dir -P check_silence.cmake
file (MAKE_DIRECTORY ${OUT})
execute_process (COMMAND ${SKIP} ${OUT}/skip.raw RESULT_VARIABLE r1)
execute_process (COMMAND ${NOSKIP} ${OUT}/noskip.raw RESULT_VARIABLE r2)
if (NOT r1 EQUAL 0 OR NOT r2 EQUAL 0)
	message (FATAL_ERROR "silence_test failed")
endif ()
execute_process (COMMAND ${CMAKE_COMMAND} -E compare_files ${OUT}/skip.raw ${OUT}/noskip.raw RESULT_VARIABLE diff)
if (NOT diff EQUAL 0)
	message (FATAL_ERROR "the engine renders differently with LXR_SKIP_SILENCE 1 and 0")
endif ()
message (STATUS "identical with and without skipping silence")
