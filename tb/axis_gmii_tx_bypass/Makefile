TOPLEVEL_LANG = verilog

SIM ?= icarus
WAVES ?= 0

COCOTB_HDL_TIMEUNIT = 1ns
COCOTB_HDL_TIMEPRECISION = 1ps

DUT      = axis_gmii_tx
TOPLEVEL = $(DUT)
MODULE   = test_axis_gmii_tx_bypass
VERILOG_SOURCES += ../../rtl/axis_gmii_tx.v
VERILOG_SOURCES += ../../rtl/lfsr.v

export PARAM_ENABLE_FCS ?= 0
export PARAM_ENABLE_PADDING ?= 0
export PARAM_PTP_TS_ENABLE ?= 0
export MII ?= 0

ifeq ($(SIM), icarus)
    PLUSARGS += -fst
    COMPILE_ARGS += $(foreach v,$(filter PARAM_%,$(.VARIABLES)),-P $(TOPLEVEL).$(subst PARAM_,,$(v))=$($(v)))
    ifeq ($(WAVES), 1)
        VERILOG_SOURCES += iverilog_dump.v
        COMPILE_ARGS += -s iverilog_dump
    endif
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
