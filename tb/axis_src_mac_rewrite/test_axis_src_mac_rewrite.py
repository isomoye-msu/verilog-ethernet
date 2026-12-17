"""
Unit test for axis_src_mac_rewrite, driven directly on AXI-Stream (no MAC).

Every output frame is compared with a Python model. Random stalls are applied
on both sides (source pauses and sink back-pressure), and a monitor checks on
every clock that the output does not change while it is stalled
(tvalid = 1, tready = 0), as AXI-Stream requires.
"""

import itertools
import logging
import os
import random

import cocotb
import cocotb_test.simulator
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

from cocotbext.axi import AxiStreamBus, AxiStreamSource, AxiStreamSink, AxiStreamFrame

MAC_A = 0xDEADBEEF1234
MAC_B = 0x02AABBCCDDEE


def model(frame, enable, mac):
    out = bytearray(frame)
    if enable:
        for i in range(6):
            if 6 + i < len(out):
                out[6 + i] = (mac >> (8 * (5 - i))) & 0xff
    return bytes(out)


def rand_frame(rng, n):
    return bytes(rng.randrange(256) for _ in range(n))


def pause_gen(rng, p):
    while True:
        yield rng.random() < p


class TB:
    def __init__(self, dut):
        self.dut = dut
        self.log = logging.getLogger("cocotb.tb")
        cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
        self.source = AxiStreamSource(AxiStreamBus.from_prefix(dut, "s_axis"), dut.clk, dut.rst)
        self.sink = AxiStreamSink(AxiStreamBus.from_prefix(dut, "m_axis"), dut.clk, dut.rst)
        dut.enable.setimmediatevalue(0)
        dut.new_src_mac.setimmediatevalue(0)
        self.stability_errors = 0
        cocotb.start_soon(self._stability_monitor())

    async def _stability_monitor(self):
        # AXI-Stream: once tvalid is high and the transfer has not happened,
        # tdata/tlast/tuser must hold until it does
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

    async def run_one(self, frame, enable, mac):
        self.dut.enable.value = enable
        self.dut.new_src_mac.value = mac
        await self.source.send(AxiStreamFrame(frame))
        rx = await self.sink.recv()
        exp = model(frame, enable, mac)
        assert bytes(rx.tdata) == exp, f"len {len(frame)} en {enable}\n got {bytes(rx.tdata).hex()}\n exp {exp.hex()}"


@cocotb.test()
async def run_test_lengths_and_enable(dut):
    """Frames of 1..20, 59..61, 1514 bytes, rewrite on and off, with random stalls.
    Short frames get only the source-MAC bytes they have; nothing else changes."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(1)
    rng = random.Random(2)
    for n in list(range(1, 21)) + [59, 60, 61, 1514]:
        for en in (0, 1):
            await tb.run_one(rand_frame(rng, n), en, MAC_A)
    assert tb.stability_errors == 0


@cocotb.test()
async def run_test_setting_change_mid_frame(dut):
    """Settings changed while a frame is passing (and while the output is stalled)
    apply to the next frame only; the frame in progress keeps the old setting."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(3, 0.0, 0.5)
    rng = random.Random(4)
    for trial in range(10):
        f1 = rand_frame(rng, 64)
        f2 = rand_frame(rng, 64)
        old = (1, MAC_A) if trial % 2 == 0 else (0, MAC_B)
        new = (0, MAC_B) if trial % 2 == 0 else (1, MAC_A)
        dut.enable.value, dut.new_src_mac.value = old
        await tb.source.send(AxiStreamFrame(f1))
        await tb.source.send(AxiStreamFrame(f2))
        # wait until the output is part-way through the source MAC of frame 1
        # (byte index 3..9) and stalled, then change the settings
        count = 0
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            v = dut.m_axis_tvalid.value.binstr == '1'
            r = dut.m_axis_tready.value.binstr == '1'
            if v and not r and 3 + trial % 6 <= count:
                break
            if v and r:
                count += 1
        await RisingEdge(dut.clk)
        dut.enable.value, dut.new_src_mac.value = new
        rx1 = await tb.sink.recv()
        rx2 = await tb.sink.recv()
        assert bytes(rx1.tdata) == model(f1, *old), f"trial {trial}: frame in progress changed"
        assert bytes(rx2.tdata) == model(f2, *new), f"trial {trial}: next frame did not get new setting"
    assert tb.stability_errors == 0


@cocotb.test()
async def run_test_random(dut):
    """300 random frames and settings, random stalls on both sides."""
    tb = TB(dut)
    await tb.reset()
    tb.stalls(5, 0.4, 0.4)
    rng = random.Random(6)
    for _ in range(300):
        n = rng.choice([rng.randrange(1, 20), rng.randrange(20, 200), 1514])
        await tb.run_one(rand_frame(rng, n), rng.randrange(2), rng.getrandbits(48))
    assert tb.stability_errors == 0


# pytest runner (lets `pytest` / the repository's CI run this bench too)

tests_dir = os.path.dirname(__file__)
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))


def test_axis_src_mac_rewrite(request):
    dut = "axis_src_mac_rewrite"
    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))
    cocotb_test.simulator.run(
        python_search=[tests_dir],
        verilog_sources=[os.path.join(rtl_dir, f"{dut}.v")],
        toplevel=dut,
        module=os.path.splitext(os.path.basename(__file__))[0],
        sim_build=sim_build,
    )
