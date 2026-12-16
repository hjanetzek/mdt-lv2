# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
# the factory pattern presets as committed (edrumsynth.lv2/patterns.ttl,
# tools/factory_patterns.manifest.ttl) == what tools/make_factory.py writes
# now from the committed presets.ttl and port map (-DPYTHON -DSRC -DOUT)
file (MAKE_DIRECTORY ${OUT})
execute_process (COMMAND ${PYTHON} -I ${SRC}/tools/make_factory.py ${OUT} ${OUT}/factory_patterns.manifest.ttl
	--presets ${SRC}/edrumsynth.lv2/presets.ttl RESULT_VARIABLE rc)
if (NOT rc EQUAL 0)
	message (FATAL_ERROR "make_factory.py failed")
endif ()
set (failed 0)
foreach (pair "edrumsynth.lv2/patterns.ttl;patterns.ttl" "tools/factory_patterns.manifest.ttl;factory_patterns.manifest.ttl")
	list (GET pair 0 committed)
	list (GET pair 1 generated)
	execute_process (COMMAND ${CMAKE_COMMAND} -E compare_files ${SRC}/${committed} ${OUT}/${generated} RESULT_VARIABLE rc)
	if (NOT rc EQUAL 0)
		message ("${committed} differs from make_factory.py's output (${OUT}/${generated}): run the 'regenerate' target")
		set (failed 1)
	endif ()
endforeach ()
if (failed)
	message (FATAL_ERROR "the factory patterns are out of date")
endif ()
