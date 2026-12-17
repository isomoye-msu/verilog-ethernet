"""
Unit test for axis_payload_patch, driven directly on AXI-Stream (no MAC).

Every output frame is compared with a Python model of the rule in the RTL
header: a request is carried out only if enable = 1, 1 <= len <= 8,
offset >= 14 and offset + len <= 2047; otherwise the frame is unchanged.
Random stalls are applied on both sides, and a monitor checks on every clock
that the output does not change while it is stalled.
"""

import logging
import os
import random

import cocotb
import cocotb_test.simulator
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

from cocotbext.axi import AxiStreamBus, AxiStreamSource, AxiStreamSink, AxiStreamFrame


def request_valid(en, off, ln):
    return bool(en) and 1 <= ln <= 8 and off >= 14 and off + ln <= 2047


def model(frame, en, off, ln, data):
    out = bytearray(frame)
    if request_valid(en, off, ln):
        for i in range(ln):
            if off + i < len(out):
                out[off + i] = (data >> (8 * i)) & 0xff
    return bytes(out)


def rand_frame(rng, n):
    return bytes(rng.randrange(256) for _ in range(n))


def pause_gen(rng, p):
    while True:
        yield rng.random() < p


DATA8 = 0x8877665544332211   # 8 different bytes: 11 lands first, 88 last


class TB:
    def __init__(self, dut):
        self.dut = dut
        self.log = logging.getLogger("cocotb.tb")
        cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
        self.source = AxiStreamSource(AxiStreamBus.from_prefix(dut, "s_axis"), dut.clk, dut.rst)
        self.sink = AxiStreamSink(AxiStreamBus.from_prefix(dut, "m_axis"), dut.clk, dut.rst)
        self.set(0, 0, 0, 0)
        self.stability_errors = 0
        cocotb.start_soon(self._stability_monitor())

    def set(self, en, off, ln, data):
        self.dut.enable.value = en
        self.dut.patch_offset.value = off
        self.dut.patch_len.value = ln
        self.dut.patch_data.value = data

    async def _stability_monitor(self):
        dut = self.dut
        held = None
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            v = dut.m_axis_tvalid.value.binstr == '1'
            r = dut.m_axis_tready.value.binstr == '1'
            now = (dut.m_axis_tdata.value.binstr, dut.m_axis_tlast.value.binstr, dut.m_axis_tuser.value.binstr)
            if held is not None:
                if not v or now != held:
                    self.stability_errors += 1
                    self.log.error("output changed while stalled: was %s, now valid=%d %s", held, v, now)
            held = now if (v and not r) else None

    async def reset(self):
        self.dut.rst.setimmediatevalue(0)
        for _ in range(2):
            await RisingEdge(self.dut.clk)
        self.dut.rst.value = 1
        for _ in range(2):
            await RisingEdge(self.dut.clk)
        self.dut.rst.value = 0
        for _ in range(2):
            await RisingEdge(self.dut.clk)

    def stalls(self, seed, p_src=0.3, p_sink=0.3):
        rng = random.Random(seed)
        self.source.set_pause_generator(pause_gen(rng, p_src))
        self.sink.set_pause_generator(pause_gen(rng, p_sink))

    async def run_one(self, frame, en, off, ln, data, label=""):
        self.set(en, off, ln, data)
        await self.source.send(AxiStreamFrame(frame))
        rx = await self.sink.recv()
        exp = model(frame, en, off, ln, data)
        got = bytes(rx.tdata)
        if got != exp:
            diff = [i for i in range(max(len(got), len(exp)))
                    if i >= len(got) or i >= len(exp) or got[i] != exp[i]]
            assert False, (f"{label} len={len(frame)} en={en} off={off} ln={ln}: "
                           f"{len(diff)} bytes differ, first at {diff[:8]}")


@cocotb.test()
async def run_test_boundaries(dut):
    """The specific cases the reviews raised, each checked against the model."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(11)
    rng = random.Random(12)
    cases = [
        # (frame length, offset, length, what it checks)
        (60, 14, 1, "first payload byte"),
        (60, 14, 8, "8 bytes from first payload byte, all 8 lanes"),
        (60, 20, 8, "all 8 patch bytes in order"),
        (60, 13, 2, "straddles header: whole request rejected"),
        (60, 12, 4, "starts in EtherType: rejected"),
        (60, 2, 4, "inside destination MAC: rejected"),
        (60, 6, 6, "on source MAC: rejected"),
        (60, 0, 8, "offset 0: rejected"),
        (60, 20, 0, "length 0: no patch"),
        (60, 20, 9, "length 9: rejected"),
        (60, 20, 15, "length 15: rejected"),
        (1514, 247, 8, "last window that worked in v1"),
        (1514, 248, 8, "failed in v1 (end = 256)"),
        (1514, 255, 1, "byte 255, unreachable in v1"),
        (1514, 256, 8, "past byte 255"),
        (1514, 1000, 8, "middle of a full frame"),
        (1514, 1506, 8, "last 8 bytes of a full frame"),
        (1514, 1510, 8, "window runs past the end: only existing bytes"),
        (60, 59, 4, "window runs past the end of a 60-byte frame"),
        (40, 50, 4, "window entirely past the end: nothing changes"),
        (2100, 2039, 8, "highest valid window (end = 2047)"),
        (2100, 2040, 8, "end = 2048: rejected"),
        (2100, 2046, 1, "highest patchable byte"),
        (2100, 2047, 1, "byte 2047: rejected"),
    ]
    for n, off, ln, what in cases:
        for en in (1, 0):
            await tb.run_one(rand_frame(rng, n), en, off, ln, DATA8, what)
    assert tb.stability_errors == 0


@cocotb.test()
async def run_test_setting_change_mid_frame(dut):
    """Settings changed while a frame is passing, at the moment the output is stalled
    inside the patch window, apply to the next frame only."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(13, 0.0, 0.5)
    rng = random.Random(14)
    for trial in range(10):
        f1 = rand_frame(rng, 80)
        f2 = rand_frame(rng, 80)
        old = (1, 20, 8, DATA8)
        new = (1, 40, 3, 0xCCBBAA) if trial % 2 == 0 else (0, 20, 8, 0)
        tb.set(*old)
        await tb.source.send(AxiStreamFrame(f1))
        await tb.source.send(AxiStreamFrame(f2))
        count = 0
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            v = dut.m_axis_tvalid.value.binstr == '1'
            r = dut.m_axis_tready.value.binstr == '1'
            if v and not r and count >= 21 + trial % 6:   # stalled inside bytes 21..26
                break
            if v and r:
                count += 1
        await RisingEdge(dut.clk)
        tb.set(*new)
        rx1 = await tb.sink.recv()
        rx2 = await tb.sink.recv()
        assert bytes(rx1.tdata) == model(f1, *old), f"trial {trial}: frame in progress changed"
        assert bytes(rx2.tdata) == model(f2, *new), f"trial {trial}: next frame did not get new setting"
    assert tb.stability_errors == 0


@cocotb.test()
async def run_test_random(dut):
    """400 random requests (any offset 0..2047, any length 0..15) on random-length
    frames, random stalls on both sides."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(15, 0.3, 0.3)
    rng = random.Random(16)
    for _ in range(400):
        n = rng.choice([rng.randrange(1, 70), rng.randrange(70, 400), 1514])
        off = rng.choice([rng.randrange(0, 30), rng.randrange(0, n + 10), rng.randrange(0, 2048)])
        ln = rng.randrange(0, 16)
        await tb.run_one(rand_frame(rng, n), rng.random() < 0.85, off, ln, rng.getrandbits(64), "random")
    assert tb.stability_errors == 0


# pytest runner (lets `pytest` / the repository's CI run this bench too)

tests_dir = os.path.dirname(__file__)
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))


def test_axis_payload_patch(request):
    dut = "axis_payload_patch"
    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))
    cocotb_test.simulator.run(
        python_search=[tests_dir],
        verilog_sources=[os.path.join(rtl_dir, f"{dut}.v")],
        toplevel=dut,
        module=os.path.splitext(os.path.basename(__file__))[0],
        sim_build=sim_build,
    )
