"""
Source-MAC rewrite with an explicit FCS stage between MAC receive and MAC transmit.

Frame goes in over MII, through the receive MAC (which strips the preamble and
FCS), through axis_src_mac_rewrite (which swaps bytes 6..11), through
axis_eth_fcs_insert (which pads if needed and appends a new FCS), and out through
the transmit MAC, which here only adds the preamble (it does NOT add an FCS).
The checks compare the frame on the output wire with a frame built independently
in Python, so the FCS is checked against Python's own CRC32, not the DUT's.
"""

import logging
import os

import cocotb
import cocotb_test.simulator
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from cocotbext.eth import GmiiFrame, MiiPhy

DST = bytes.fromhex('112233445566')
SRC_OLD = bytes.fromhex('AABBCCDDEEFF')
SRC_NEW = bytes.fromhex('DEADBEEF1234')
ETYPE = bytes.fromhex('0800')


def build_frame(src, n_payload=46, dst=DST):
    return bytearray(dst + src + ETYPE + bytes(i % 256 for i in range(n_payload)))


class TB:
    def __init__(self, dut, speed=100e6):
        self.dut = dut
        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        cocotb.start_soon(Clock(dut.logic_clk, 40, units="ns").start())

        self.mii_phy = MiiPhy(dut.mii_txd, dut.mii_tx_er, dut.mii_tx_en, dut.mii_tx_clk,
            dut.mii_rxd, dut.mii_rx_er, dut.mii_rx_dv, dut.mii_rx_clk, speed=speed)

        dut.cfg_ifg.setimmediatevalue(12)
        dut.cfg_tx_enable.setimmediatevalue(0)
        dut.cfg_rx_enable.setimmediatevalue(0)
        dut.enable.setimmediatevalue(1)
        dut.new_src_mac.setimmediatevalue(int.from_bytes(SRC_NEW, 'big'))

    async def reset(self):
        self.dut.rst.setimmediatevalue(0)
        self.dut.logic_rst.setimmediatevalue(0)
        for _ in range(10):
            await RisingEdge(self.dut.logic_clk)
        self.dut.rst.value = 1
        self.dut.logic_rst.value = 1
        for _ in range(10):
            await RisingEdge(self.dut.logic_clk)
        self.dut.rst.value = 0
        self.dut.logic_rst.value = 0
        for _ in range(10):
            await RisingEdge(self.dut.logic_clk)
        self.dut.cfg_tx_enable.value = 1
        self.dut.cfg_rx_enable.value = 1

    def set_mac(self, mac):
        self.dut.new_src_mac.value = int.from_bytes(mac, 'big')


async def setup(dut):
    tb = TB(dut)
    tb.mii_phy.rx.ifg = 12
    await tb.reset()
    return tb


def check_out(rx, expected_payload, label):
    exp = GmiiFrame.from_payload(expected_payload)
    assert rx.error is None, f"{label}: frame error {rx.error}"
    assert rx.check_fcs(), f"{label}: FCS on the wire is not valid"
    assert rx.data == exp.data, (
        f"{label}: wire bytes differ\n got {bytes(rx.data).hex()}\n exp {bytes(exp.data).hex()}")


@cocotb.test()
async def run_test_src_mac_rewritten(dut):
    """Old source MAC in; new source MAC out, valid new FCS, all other bytes unchanged."""
    tb = await setup(dut)

    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))
    rx = await tb.mii_phy.tx.recv()

    check_out(rx, build_frame(SRC_NEW), "rewrite")

    off = rx.get_preamble_len()
    in_fcs = GmiiFrame.from_payload(build_frame(SRC_OLD)).data[-4:]
    out_fcs = rx.data[-4:]
    tb.log.info("source MAC out: %s", bytes(rx.data[off+6:off+12]).hex())
    tb.log.info("FCS in  (old): %s", bytes(in_fcs).hex())
    tb.log.info("FCS out (new): %s", bytes(out_fcs).hex())
    assert in_fcs != out_fcs, "FCS should have changed"
    assert tb.mii_phy.tx.empty()


@cocotb.test()
async def run_test_one_byte_change(dut):
    """Only the last source-MAC byte changes (EE:FF -> EE:00); the FCS still has to be new."""
    tb = await setup(dut)
    new = SRC_OLD[:5] + b'\x00'
    tb.set_mac(new)

    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))
    rx = await tb.mii_phy.tx.recv()

    check_out(rx, build_frame(new), "one byte")
    assert tb.mii_phy.tx.empty()


@cocotb.test()
async def run_test_disabled_passthrough(dut):
    """enable = 0: frame leaves exactly as it arrived (same bytes, same FCS)."""
    tb = await setup(dut)
    tb.dut.enable.value = 0

    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))
    rx = await tb.mii_phy.tx.recv()

    check_out(rx, build_frame(SRC_OLD), "passthrough")
    assert tb.mii_phy.tx.empty()


@cocotb.test()
async def run_test_many_frames(dut):
    """Back-to-back frames of different sizes, including a minimum-size and a large one."""
    tb = await setup(dut)
    sizes = list(range(46, 80)) + [512, 1500] + [46] * 5

    for n in sizes:
        await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD, n)))

    for n in sizes:
        rx = await tb.mii_phy.tx.recv()
        check_out(rx, build_frame(SRC_NEW, n), f"payload {n}")

    assert tb.mii_phy.tx.empty()
    tb.log.info("%d frames rewritten and re-sealed", len(sizes))


@cocotb.test()
async def run_test_bad_fcs_dropped(dut):
    """A frame with a bad FCS on the way in is dropped by the receive FIFO, not rewritten."""
    tb = await setup(dut)

    bad = GmiiFrame.from_payload(build_frame(SRC_OLD))
    off = bad.get_preamble_len()
    bad.data[off + 20] ^= 0xFF           # corrupt a payload byte, FCS now stale

    await tb.mii_phy.rx.send(bad)
    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))

    rx = await tb.mii_phy.tx.recv()
    check_out(rx, build_frame(SRC_NEW), "good frame after bad")
    assert tb.mii_phy.tx.empty(), "the corrupted frame should not have been sent out"


@cocotb.test()
async def run_test_runt_frame_padded_once(dut):
    """A short frame (24 bytes, no padding) is padded to 60 bytes by our FCS stage, then sealed once."""
    tb = await setup(dut)
    short = build_frame(SRC_OLD, 10)                      # 14 + 10 = 24 bytes
    await tb.mii_phy.rx.send(GmiiFrame.from_payload(short, min_len=0))
    rx = await tb.mii_phy.tx.recv()

    # expected: new source MAC, zero padding up to 60 bytes, one FCS
    check_out(rx, build_frame(SRC_NEW, 10), "runt")
    off = rx.get_preamble_len()
    assert len(rx.data) - off == 64, f"wire frame length {len(rx.data) - off}, expected 64"
    assert tb.mii_phy.tx.empty()


# pytest runner (lets `pytest` / the repository's CI run this bench too)

tests_dir = os.path.dirname(__file__)
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))
axis_rtl_dir = os.path.abspath(os.path.join(rtl_dir, '..', 'lib', 'axis', 'rtl'))


def test_eth_mac_mii_srcmac_fcs(request):
    dut = "eth_mac_mii_srcmac_fcs_loop"
    verilog_sources = [os.path.join(tests_dir, f"{dut}.v")] + [
        os.path.join(rtl_dir, f) for f in [
            "axis_src_mac_rewrite.v", "axis_eth_fcs_insert.v", "eth_mac_mii_fifo.v",
            "eth_mac_mii.v", "ssio_sdr_in.v", "mii_phy_if.v", "eth_mac_1g.v",
            "axis_gmii_rx.v", "axis_gmii_tx.v", "lfsr.v"]] + [
        os.path.join(axis_rtl_dir, f) for f in [
            "axis_adapter.v", "axis_async_fifo.v", "axis_async_fifo_adapter.v"]]
    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))
    cocotb_test.simulator.run(
        python_search=[tests_dir],
        verilog_sources=verilog_sources,
        toplevel=dut,
        module=os.path.splitext(os.path.basename(__file__))[0],
        sim_build=sim_build,
    )
