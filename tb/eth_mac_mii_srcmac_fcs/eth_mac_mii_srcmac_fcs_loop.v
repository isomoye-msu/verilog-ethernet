// Test top: MII MAC with FIFOs, receive stream -> source-MAC rewrite -> explicit FCS insert -> transmit.
// Here the FCS is created by axis_eth_fcs_insert in our own path, and the transmit MAC is told
// not to add one (ENABLE_FCS = 0) and not to pad (padding is done by the inserter).

`resetall
`timescale 1ns / 1ps
`default_nettype none

module eth_mac_mii_srcmac_fcs_loop #
(
    parameter TARGET = "GENERIC",
    parameter CLOCK_INPUT_STYLE = "BUFIO2",
    parameter MIN_FRAME_LENGTH = 64,
    parameter TX_FIFO_DEPTH = 4096,
    parameter RX_FIFO_DEPTH = 4096
)
(
    input  wire        rst,
    input  wire        logic_clk,
    input  wire        logic_rst,

    input  wire        enable,
    input  wire [47:0] new_src_mac,

    input  wire        mii_rx_clk,
    input  wire [3:0]  mii_rxd,
    input  wire        mii_rx_dv,
    input  wire        mii_rx_er,
    input  wire        mii_tx_clk,
    output wire [3:0]  mii_txd,
    output wire        mii_tx_en,
    output wire        mii_tx_er,

    output wire        tx_error_underflow,
    output wire        tx_fifo_overflow,
    output wire        tx_fifo_bad_frame,
    output wire        tx_fifo_good_frame,
    output wire        rx_error_bad_frame,
    output wire        rx_error_bad_fcs,
    output wire        rx_fifo_overflow,
    output wire        rx_fifo_bad_frame,
    output wire        rx_fifo_good_frame,

    input  wire [7:0]  cfg_ifg,
    input  wire        cfg_tx_enable,
    input  wire        cfg_rx_enable
);

wire [7:0] rx_tdata;
wire       rx_tvalid, rx_tready, rx_tlast, rx_tuser;
wire [7:0] rw_tdata;
wire       rw_tvalid, rw_tready, rw_tlast, rw_tuser;
wire [7:0] tx_tdata;
wire       tx_tvalid, tx_tready, tx_tlast, tx_tuser;
wire       fcs_busy;

axis_src_mac_rewrite rewrite_inst (
    .clk(logic_clk),
    .rst(logic_rst),
    .enable(enable),
    .new_src_mac(new_src_mac),
    .s_axis_tdata(rx_tdata),
    .s_axis_tvalid(rx_tvalid),
    .s_axis_tready(rx_tready),
    .s_axis_tlast(rx_tlast),
    .s_axis_tuser(rx_tuser),
    .m_axis_tdata(rw_tdata),
    .m_axis_tvalid(rw_tvalid),
    .m_axis_tready(rw_tready),
    .m_axis_tlast(rw_tlast),
    .m_axis_tuser(rw_tuser)
);

// Our own FCS stage: pads short frames, then appends a fresh CRC-32 over the rewritten bytes
axis_eth_fcs_insert #(
    .ENABLE_PADDING(1),
    .MIN_FRAME_LENGTH(MIN_FRAME_LENGTH)
) fcs_inst (
    .clk(logic_clk),
    .rst(logic_rst),
    .s_axis_tdata(rw_tdata),
    .s_axis_tvalid(rw_tvalid),
    .s_axis_tready(rw_tready),
    .s_axis_tlast(rw_tlast),
    .s_axis_tuser(rw_tuser),
    .m_axis_tdata(tx_tdata),
    .m_axis_tvalid(tx_tvalid),
    .m_axis_tready(tx_tready),
    .m_axis_tlast(tx_tlast),
    .m_axis_tuser(tx_tuser),
    .busy(fcs_busy)
);

eth_mac_mii_fifo #(
    .TARGET(TARGET),
    .CLOCK_INPUT_STYLE(CLOCK_INPUT_STYLE),
    .AXIS_DATA_WIDTH(8),
    .ENABLE_PADDING(0),
    .ENABLE_FCS(0),
    .MIN_FRAME_LENGTH(MIN_FRAME_LENGTH),
    .TX_FIFO_DEPTH(TX_FIFO_DEPTH),
    .RX_FIFO_DEPTH(RX_FIFO_DEPTH)
) mac_inst (
    .rst(rst),
    .logic_clk(logic_clk),
    .logic_rst(logic_rst),

    .tx_axis_tdata(tx_tdata),
    .tx_axis_tkeep(1'b1),
    .tx_axis_tvalid(tx_tvalid),
    .tx_axis_tready(tx_tready),
    .tx_axis_tlast(tx_tlast),
    .tx_axis_tuser(tx_tuser),

    .rx_axis_tdata(rx_tdata),
    .rx_axis_tkeep(),
    .rx_axis_tvalid(rx_tvalid),
    .rx_axis_tready(rx_tready),
    .rx_axis_tlast(rx_tlast),
    .rx_axis_tuser(rx_tuser),

    .mii_rx_clk(mii_rx_clk),
    .mii_rxd(mii_rxd),
    .mii_rx_dv(mii_rx_dv),
    .mii_rx_er(mii_rx_er),
    .mii_tx_clk(mii_tx_clk),
    .mii_txd(mii_txd),
    .mii_tx_en(mii_tx_en),
    .mii_tx_er(mii_tx_er),

    .tx_error_underflow(tx_error_underflow),
    .tx_fifo_overflow(tx_fifo_overflow),
    .tx_fifo_bad_frame(tx_fifo_bad_frame),
    .tx_fifo_good_frame(tx_fifo_good_frame),
    .rx_error_bad_frame(rx_error_bad_frame),
    .rx_error_bad_fcs(rx_error_bad_fcs),
    .rx_fifo_overflow(rx_fifo_overflow),
    .rx_fifo_bad_frame(rx_fifo_bad_frame),
    .rx_fifo_good_frame(rx_fifo_good_frame),

    .cfg_ifg(cfg_ifg),
    .cfg_tx_enable(cfg_tx_enable),
    .cfg_rx_enable(cfg_rx_enable)
);

endmodule

`resetall
