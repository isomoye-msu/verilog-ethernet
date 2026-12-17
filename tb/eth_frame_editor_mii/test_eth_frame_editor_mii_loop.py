"""
System test: eth_frame_editor between a real receive MAC and transmit MAC (MII, loopback).

Frame goes in over MII, through the receive MAC (checks and strips the FCS; the
receive frame FIFO drops bad frames), through eth_frame_editor (source-MAC
rewrite -> payload patch -> FCS insert), and out through the transmit MAC, which
only adds the preamble (ENABLE_FCS = 0, ENABLE_PADDING = 0).

Each output frame is compared byte for byte with a frame built independently in
Python, including its FCS (Python's zlib CRC-32), so the check does not trust the
design's own CRC.
"""

import logging
import os

import cocotb
import cocotb_test.simulator
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge

from cocotbext.eth import GmiiFrame, MiiPhy

DST = bytes.fromhex('112233445566')
SRC_OLD = bytes.fromhex('AABBCCDDEEFF')
SRC_NEW = bytes.fromhex('DEADBEEF1234')
ETYPE = bytes.fromhex('0800')


def build_frame(src, n_payload=46, dst=DST):
    return bytearray(dst + src + ETYPE + bytes(i % 256 for i in range(n_payload)))


def patched(frame, offset, data):
    out = bytearray(frame)
    for i, b in enumerate(data):
        if offset + i < len(out):
            out[offset + i] = b
    return out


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
        self.set_src_mac(1)
        self.set_patch(None)

    def set_src_mac(self, enable, mac=SRC_NEW):
        self.dut.enable.value = enable
        self.dut.new_src_mac.value = int.from_bytes(mac, 'big')

    def set_patch(self, offset, data=b''):
        # data: bytes, first byte lands at `offset`; None = patch off
        if offset is None:
            self.dut.patch_enable.value = 0
            self.dut.patch_offset.value = 0
            self.dut.patch_len.value = 0
            self.dut.patch_data.value = 0
        else:
            self.dut.patch_enable.value = 1
            self.dut.patch_offset.value = offset
            self.dut.patch_len.value = len(data)
            self.dut.patch_data.value = int.from_bytes(bytes(data).ljust(8, b'\x00'), 'little')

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


async def setup(dut, speed=100e6):
    tb = TB(dut, speed)
    tb.mii_phy.rx.ifg = 12
    await tb.reset()
    return tb


def check_out(rx, expected_payload, label):
    exp = GmiiFrame.from_payload(expected_payload)
    assert rx.error is None, f"{label}: frame error {rx.error}"
    assert rx.check_fcs(), f"{label}: FCS on the wire is not valid"
    assert rx.data == exp.data, (
        f"{label}: wire bytes differ\n got {bytes(rx.data).hex()}\n exp {bytes(exp.data).hex()}")


async def loop(tb, frame, expected, label):
    await tb.mii_phy.rx.send(GmiiFrame.from_payload(frame))
    rx = await tb.mii_phy.tx.recv()
    check_out(rx, expected, label)
    assert tb.mii_phy.tx.empty()
    return rx


@cocotb.test()
async def run_test_payload_byte_patched(dut):
    """Source MAC rewritten and byte 20 changed to 0xAA; the new FCS is E8 43 E6 DF."""
    tb = await setup(dut)
    tb.set_patch(20, b'\xAA')
    rx = await loop(tb, build_frame(SRC_OLD), patched(build_frame(SRC_NEW), 20, b'\xAA'), "byte 20")
    assert bytes(rx.data[-4:]) == bytes.fromhex('E843E6DF'), f"FCS {bytes(rx.data[-4:]).hex()}"


@cocotb.test()
async def run_test_enable_combinations(dut):
    """All four on/off combinations of source-MAC rewrite and payload patch."""
    tb = await setup(dut)
    data = b'\x01\x02\x03\x04'
    for src_en in (0, 1):
        for patch_en in (0, 1):
            tb.set_src_mac(src_en)
            tb.set_patch(30 if patch_en else None, data)
            exp = build_frame(SRC_NEW if src_en else SRC_OLD)
            if patch_en:
                exp = patched(exp, 30, data)
            await loop(tb, build_frame(SRC_OLD), exp, f"src_en={src_en} patch_en={patch_en}")


@cocotb.test()
async def run_test_eight_byte_patch(dut):
    """All 8 patch bytes, each different, land in order."""
    tb = await setup(dut)
    data = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])
    tb.set_patch(14, data)
    await loop(tb, build_frame(SRC_OLD), patched(build_frame(SRC_NEW), 14, data), "8 bytes at 14")


@cocotb.test()
async def run_test_header_requests_rejected(dut):
    """Requests that start in the header (destination MAC, source MAC, EtherType),
    including ones that run on into the payload, change nothing."""
    tb = await setup(dut)
    for off, ln in [(2, 4), (6, 6), (12, 2), (13, 2), (12, 4), (10, 8)]:
        tb.set_patch(off, bytes([0xFF] * ln))
        await loop(tb, build_frame(SRC_OLD), build_frame(SRC_NEW), f"offset {off} len {ln}")


@cocotb.test()
async def run_test_far_patch_full_frame(dut):
    """Patches deep inside a full-size (1514-byte) frame, beyond byte 255."""
    tb = await setup(dut)
    data = bytes([0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8])
    for off in (248, 255, 1000, 1506):
        tb.set_patch(off, data)
        frame = build_frame(SRC_OLD, 1500)
        await loop(tb, frame, patched(build_frame(SRC_NEW, 1500), off, data), f"offset {off}")


@cocotb.test()
async def run_test_bad_fcs_dropped_then_good(dut):
    """A frame with a bad FCS on the way in is dropped by the receive FIFO;
    the good frame right behind it is edited and sent."""
    tb = await setup(dut)
    tb.set_patch(20, b'\xAA')
    bad = GmiiFrame.from_payload(build_frame(SRC_OLD))
    off = bad.get_preamble_len()
    bad.data[off + 20] ^= 0xFF           # corrupt a payload byte, FCS now stale
    await tb.mii_phy.rx.send(bad)
    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))
    rx = await tb.mii_phy.tx.recv()
    check_out(rx, patched(build_frame(SRC_NEW), 20, b'\xAA'), "good frame after bad")
    assert tb.mii_phy.tx.empty(), "the corrupted frame should not have been sent out"


@cocotb.test()
async def run_test_short_frames_padded_once(dut):
    """Frames of 24, 59, 60 and 61 bytes (before FCS): short ones are padded to 60
    bytes by the editor and sealed with one FCS; none gets a second FCS."""
    tb = await setup(dut)
    tb.set_patch(20, b'\xAA')
    for n_payload in (10, 45, 46, 47):
        frame = build_frame(SRC_OLD, n_payload)
        await tb.mii_phy.rx.send(GmiiFrame.from_payload(frame, min_len=0))
        rx = await tb.mii_phy.tx.recv()
        check_out(rx, patched(build_frame(SRC_NEW, n_payload), 20, b'\xAA'), f"{14 + n_payload} bytes")
        wire_len = len(rx.data) - rx.get_preamble_len()
        assert wire_len == max(64, 14 + n_payload + 4), f"wire length {wire_len}"
    assert tb.mii_phy.tx.empty()


@cocotb.test()
async def run_test_many_frames(dut):
    """41 back-to-back frames of different sizes, all edited."""
    tb = await setup(dut)
    tb.set_patch(25, b'\x5A\x5A')
    sizes = list(range(46, 80)) + [512, 1500] + [46] * 5
    for n in sizes:
        await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD, n)))
    for n in sizes:
        rx = await tb.mii_phy.tx.recv()
        check_out(rx, patched(build_frame(SRC_NEW, n), 25, b'\x5A\x5A'), f"payload {n}")
    assert tb.mii_phy.tx.empty()


@cocotb.test()
async def run_test_10mbps(dut):
    """Same edit at 10 Mb/s MII, including a bad frame followed by a good one."""
    tb = await setup(dut, speed=10e6)
    tb.set_patch(20, b'\xAA')
    bad = GmiiFrame.from_payload(build_frame(SRC_OLD))
    bad.data[bad.get_preamble_len() + 30] ^= 0x01
    await tb.mii_phy.rx.send(bad)
    await tb.mii_phy.rx.send(GmiiFrame.from_payload(build_frame(SRC_OLD)))
    rx = await tb.mii_phy.tx.recv()
    check_out(rx, patched(build_frame(SRC_NEW), 20, b'\xAA'), "10 Mb/s")
    assert tb.mii_phy.tx.empty()


# pytest runner (lets `pytest` / the repository's CI run this bench too)

tests_dir = os.path.dirname(__file__)
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))
lib_dir = os.path.abspath(os.path.join(rtl_dir, '..', 'lib'))
axis_rtl_dir = os.path.abspath(os.path.join(lib_dir, 'axis', 'rtl'))


def test_eth_frame_editor_mii(request):
    dut = "eth_frame_editor_mii_loop"
    verilog_sources = [
        os.path.join(tests_dir, f"{dut}.v"),
        os.path.join(rtl_dir, "eth_frame_editor.v"),
        os.path.join(rtl_dir, "axis_src_mac_rewrite.v"),
        os.path.join(rtl_dir, "axis_payload_patch.v"),
        os.path.join(rtl_dir, "axis_eth_fcs_insert.v"),
        os.path.join(rtl_dir, "eth_mac_mii_fifo.v"),
        os.path.join(rtl_dir, "eth_mac_mii.v"),
        os.path.join(rtl_dir, "ssio_sdr_in.v"),
        os.path.join(rtl_dir, "mii_phy_if.v"),
        os.path.join(rtl_dir, "eth_mac_1g.v"),
        os.path.join(rtl_dir, "axis_gmii_rx.v"),
        os.path.join(rtl_dir, "axis_gmii_tx.v"),
        os.path.join(rtl_dir, "lfsr.v"),
        os.path.join(axis_rtl_dir, "axis_adapter.v"),
        os.path.join(axis_rtl_dir, "axis_async_fifo.v"),
        os.path.join(axis_rtl_dir, "axis_async_fifo_adapter.v"),
    ]
    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))
    cocotb_test.simulator.run(
        python_search=[tests_dir],
        verilog_sources=verilog_sources,
        toplevel=dut,
        module=os.path.splitext(os.path.basename(__file__))[0],
        sim_build=sim_build,
    )
