"""
Direct test of axis_gmii_tx with ENABLE_FCS = 0 (FCS supplied upstream), no FIFOs.

Checks, in GMII (1G) and MII mode, with ENABLE_PADDING = 0 and 1:
  - frames go out byte-for-byte as given: no FCS added, no padding added
  - a frame marked bad (tuser on the last beat) raises TX_ER while TX_EN is high
  - an underflow (source stops mid-frame) raises TX_ER, and the next frame is clean
"""

import os

import cocotb
import cocotb_test.simulator
import pytest
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge

from cocotbext.axi import AxiStreamBus, AxiStreamSource, AxiStreamFrame
from cocotbext.eth import GmiiSink


async def setup(dut):
    mii = int(os.environ.get("MII", "0"))
    cocotb.start_soon(Clock(dut.clk, 8, units="ns").start())
    src = AxiStreamSource(AxiStreamBus.from_prefix(dut, "s_axis"), dut.clk, dut.rst)
    sink = GmiiSink(dut.gmii_txd, dut.gmii_tx_er, dut.gmii_tx_en,
                    dut.clk, dut.rst, dut.clk_enable, dut.mii_select)
    dut.clk_enable.value = 1
    dut.mii_select.value = mii
    dut.cfg_ifg.value = 12
    dut.cfg_tx_enable.value = 1
    dut.ptp_ts.value = 0
    dut.rst.value = 1
    for _ in range(4):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    for _ in range(4):
        await RisingEdge(dut.clk)
    return src, sink, mii


def frame(n=64):
    return bytes((i * 7 + 3) & 0xff for i in range(n))


def wire_bytes(rx):
    return bytes(rx.get_payload(strip_fcs=False))


def no_error(rx):
    return rx.error is None or not any(rx.error)


@cocotb.test()
async def run_test_marked_frame(dut):
    """good / marked bad / good, back to back"""
    src, sink, _ = await setup(dut)
    d = frame()
    for k in range(3):
        f = AxiStreamFrame(d)
        if k == 1:
            f.tuser = 1
        await src.send(f)
    for k in range(3):
        rx = await sink.recv()
        assert wire_bytes(rx) == d, f"frame {k}: bytes changed or added (len {len(wire_bytes(rx))})"
        if k == 1:
            assert rx.error is not None and rx.error[-1] == 1, f"marked frame: TX_ER not raised ({rx.error})"
        else:
            assert no_error(rx), f"frame {k}: unexpected TX_ER"
    assert sink.empty()


@cocotb.test()
async def run_test_underflow(dut):
    """source stops mid-frame: frame flagged with TX_ER, next frame clean"""
    src, sink, mii = await setup(dut)
    d = frame()
    await src.send(AxiStreamFrame(d))
    for _ in range(40 if mii else 20):
        await RisingEdge(dut.clk)
    src.pause = True
    for _ in range(10):
        await RisingEdge(dut.clk)
    src.pause = False
    await src.send(AxiStreamFrame(d))
    rx1 = await sink.recv()
    assert rx1.error is not None and rx1.error[-1] == 1, f"underflow not flagged ({rx1.error})"
    while True:
        rx2 = await sink.recv()
        if wire_bytes(rx2) == d:
            break
    assert no_error(rx2), "frame after underflow has TX_ER"


@cocotb.test()
async def run_test_no_padding_in_bypass(dut):
    """short frames (2..63 bytes) go out exactly as given, even if ENABLE_PADDING = 1:
    with ENABLE_FCS = 0 the frame already ends with its FCS, so nothing may follow it.
    (1-byte frames are not supported by the library transmitter in any mode: it takes
    the first byte during the preamble without checking tlast. The frame editor always
    sends at least 64 bytes, so this does not arise.)"""
    src, sink, _ = await setup(dut)
    lengths = [2, 3, 10, 20, 59, 60, 63, 64]
    for n in lengths:
        await src.send(AxiStreamFrame(frame(n)))
    for n in lengths:
        rx = await sink.recv()
        assert wire_bytes(rx) == frame(n), f"{n}-byte frame came out as {len(wire_bytes(rx))} bytes"
        assert no_error(rx)
    assert sink.empty()


# pytest runner (lets `pytest` / the repository's CI run this bench too)

tests_dir = os.path.dirname(__file__)
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))


@pytest.mark.parametrize("enable_padding", [0, 1])
@pytest.mark.parametrize("mii", [0, 1])
def test_axis_gmii_tx_bypass(request, mii, enable_padding):
    dut = "axis_gmii_tx"
    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))
    cocotb_test.simulator.run(
        python_search=[tests_dir],
        verilog_sources=[os.path.join(rtl_dir, "axis_gmii_tx.v"), os.path.join(rtl_dir, "lfsr.v")],
        toplevel=dut,
        module=os.path.splitext(os.path.basename(__file__))[0],
        parameters={"ENABLE_FCS": 0, "ENABLE_PADDING": enable_padding, "PTP_TS_ENABLE": 0},
        extra_env={"MII": str(mii)},
        sim_build=sim_build,
    )
