TOPLEVEL_LANG = verilog

SIM ?= icarus
WAVES ?= 0

COCOTB_HDL_TIMEUNIT = 1ns
COCOTB_HDL_TIMEPRECISION = 1ps

DUT      = eth_frame_editor_mii_loop
TOPLEVEL = $(DUT)
MODULE   = test_eth_frame_editor_mii_loop
VERILOG_SOURCES += $(DUT).v
VERILOG_SOURCES += ../../rtl/eth_frame_editor.v
VERILOG_SOURCES += ../../rtl/axis_src_mac_rewrite.v
VERILOG_SOURCES += ../../rtl/axis_payload_patch.v
VERILOG_SOURCES += ../../rtl/axis_eth_fcs_insert.v
VERILOG_SOURCES += ../../rtl/eth_mac_mii_fifo.v
VERILOG_SOURCES += ../../rtl/eth_mac_mii.v
VERILOG_SOURCES += ../../rtl/ssio_sdr_in.v
VERILOG_SOURCES += ../../rtl/mii_phy_if.v
VERILOG_SOURCES += ../../rtl/eth_mac_1g.v
VERILOG_SOURCES += ../../rtl/axis_gmii_rx.v
VERILOG_SOURCES += ../../rtl/axis_gmii_tx.v
VERILOG_SOURCES += ../../rtl/lfsr.v
VERILOG_SOURCES += ../../lib/axis/rtl/axis_adapter.v
VERILOG_SOURCES += ../../lib/axis/rtl/axis_async_fifo.v
VERILOG_SOURCES += ../../lib/axis/rtl/axis_async_fifo_adapter.v

ifeq ($(SIM), icarus)
    PLUSARGS += -fst
    COMPILE_ARGS += $(foreach v,$(filter PARAM_%,$(.VARIABLES)),-P $(TOPLEVEL).$(subst PARAM_,,$(v))=$($(v)))
    ifeq ($(WAVES), 1)
        VERILOG_SOURCES += iverilog_dump.v
        COMPILE_ARGS += -s iverilog_dump
    endif
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
