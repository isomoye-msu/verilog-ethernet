TOPLEVEL_LANG = verilog

SIM ?= icarus
WAVES ?= 0

COCOTB_HDL_TIMEUNIT = 1ns
COCOTB_HDL_TIMEPRECISION = 1ps

DUT      = axis_src_mac_rewrite
TOPLEVEL = $(DUT)
MODULE   = test_axis_src_mac_rewrite
VERILOG_SOURCES += ../../rtl/axis_src_mac_rewrite.v

ifeq ($(SIM), icarus)
    PLUSARGS += -fst
    COMPILE_ARGS += $(foreach v,$(filter PARAM_%,$(.VARIABLES)),-P $(TOPLEVEL).$(subst PARAM_,,$(v))=$($(v)))
    ifeq ($(WAVES), 1)
        VERILOG_SOURCES += iverilog_dump.v
        COMPILE_ARGS += -s iverilog_dump
    endif
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
