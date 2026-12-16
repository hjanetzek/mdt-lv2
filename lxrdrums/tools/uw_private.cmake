# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
# The bundle's private copy of uniwidgets' Tk runtime (-DSRC -DOUT -DNAME):
# SRC (third_party/uniwidgets: the library's files at the commit in PIN,
# unchanged) copied to OUT (<bundle>/NAME) with its imports renamed from
# uniwidgets to NAME, plus LICENSE, PIN and a README.
#
# Why a private name: zynthian runs every widget in one Python process, and
# the first module named "uniwidgets" would serve them all. The bundle's
# widget module loads this package under NAME (or an installed uniwidgets
# whose API fits): zyngui/zynthian_widget_edrumsynth.py.
if (NOT SRC OR NOT OUT OR NOT NAME)
	message (FATAL_ERROR "uw_private.cmake: -DSRC -DOUT -DNAME")
endif ()
file (STRINGS ${SRC}/PIN pin LIMIT_COUNT 1)
string (STRIP "${pin}" pin)
file (REMOVE_RECURSE ${OUT})
file (GLOB_RECURSE sources RELATIVE ${SRC}/uniwidgets ${SRC}/uniwidgets/*.py)
list (SORT sources)
foreach (rel ${sources})
	file (READ ${SRC}/uniwidgets/${rel} text)
	# the absolute imports: "from uniwidgets.x import", "from uniwidgets import",
	# "import uniwidgets" (at any indent: also the ones inside functions)
	string (REGEX REPLACE "(^|\n)([ \t]*)from uniwidgets([. ])" "\\1\\2from ${NAME}\\3" text "${text}")
	string (REGEX REPLACE "(^|\n)([ \t]*)import uniwidgets([. \n])" "\\1\\2import ${NAME}\\3" text "${text}")
	if (text MATCHES "(^|\n)[ \t]*(from|import) uniwidgets[. \n]")
		message (FATAL_ERROR "uw_private.cmake: ${rel}: an import of uniwidgets is left")
	endif ()
	file (WRITE ${OUT}/${rel} "${text}")
endforeach ()
file (COPY ${SRC}/LICENSE DESTINATION ${OUT})
file (WRITE ${OUT}/PIN "${pin}\n")
file (WRITE ${OUT}/README
	"${NAME}: a copy of uniwidgets' Tk runtime (https://github.com/hjanetzek/uniwidgets, commit ${pin},\n"
	"GPL-3.0-or-later: LICENSE), with its imports renamed to ${NAME}. eDrumSynth's zynthian widget\n"
	"(../zynthian_widget_edrumsynth.py) uses it when no installed uniwidgets fits. Source of this copy:\n"
	"mdt-lv2, lxrdrums/third_party/uniwidgets (tools/update_uniwidgets.sh).\n")
