// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

/*
 * Ethernet frame editor (8-bit AXI-Stream), for use between a receive MAC and
 * a transmit MAC.
 *
 *   s_axis (from RX MAC, FCS already checked and stripped)
 *     -> [1] axis_src_mac_rewrite  replaces the source MAC (bytes 6..11)
 *     -> [2] axis_payload_patch    replaces up to 8 bytes at offset >= 14
 *     -> [3] axis_eth_fcs_insert   pads to minimum length, appends a new FCS
 *   m_axis (to TX MAC)
 *
 * The new FCS is calculated here, in stage [3], over the frame as edited.
 * The TX MAC must therefore be built with ENABLE_FCS = 0 (do not add another
 * FCS) and ENABLE_PADDING = 0 (padding is done here, before the FCS).
 *
 * Frame capture: use a MAC wrapper with a frame FIFO on receive
 * (e.g. eth_mac_mii_fifo with RX_FRAME_FIFO = 1, RX_DROP_BAD_FRAME = 1), so a
 * frame reaches this editor only once it has fully arrived with a good FCS.
 *
 * Control inputs are sampled once per frame (when its first byte is accepted);
 * changes take effect from the next frame. See the stage modules for details.
 */
module eth_frame_editor #
(
    parameter MIN_FRAME_LENGTH = 64     // including the 4 FCS bytes
)
(
    input  wire        clk,
    input  wire        rst,

    /*
     * Control
     */
    input  wire        src_mac_enable,
    input  wire [47:0] new_src_mac,     // first byte on the wire is [47:40]
    input  wire        patch_enable,
    input  wire [10:0] patch_offset,    // >= 14
    input  wire [3:0]  patch_len,       // 1..8
    input  wire [63:0] patch_data,      // patch_data[7:0] lands at patch_offset

    /*
     * AXI-Stream input (from receive MAC)
     */
    input  wire [7:0]  s_axis_tdata,
    input  wire        s_axis_tvalid,
    output wire        s_axis_tready,
    input  wire        s_axis_tlast,
    input  wire        s_axis_tuser,

    /*
     * AXI-Stream output (to transmit MAC, frame includes its FCS)
     */
    output wire [7:0]  m_axis_tdata,
    output wire        m_axis_tvalid,
    input  wire        m_axis_tready,
    output wire        m_axis_tlast,
    output wire        m_axis_tuser,

    output wire        busy             // FCS stage is processing a frame
);

wire [7:0] rw_tdata;
wire       rw_tvalid, rw_tready, rw_tlast, rw_tuser;
wire [7:0] pp_tdata;
wire       pp_tvalid, pp_tready, pp_tlast, pp_tuser;

axis_src_mac_rewrite rewrite_inst (
    .clk(clk),
    .rst(rst),
    .enable(src_mac_enable),
    .new_src_mac(new_src_mac),
    .s_axis_tdata(s_axis_tdata),
    .s_axis_tvalid(s_axis_tvalid),
    .s_axis_tready(s_axis_tready),
    .s_axis_tlast(s_axis_tlast),
    .s_axis_tuser(s_axis_tuser),
    .m_axis_tdata(rw_tdata),
    .m_axis_tvalid(rw_tvalid),
    .m_axis_tready(rw_tready),
    .m_axis_tlast(rw_tlast),
    .m_axis_tuser(rw_tuser)
);

axis_payload_patch patch_inst (
    .clk(clk),
    .rst(rst),
    .enable(patch_enable),
    .patch_offset(patch_offset),
    .patch_len(patch_len),
    .patch_data(patch_data),
    .s_axis_tdata(rw_tdata),
    .s_axis_tvalid(rw_tvalid),
    .s_axis_tready(rw_tready),
    .s_axis_tlast(rw_tlast),
    .s_axis_tuser(rw_tuser),
    .m_axis_tdata(pp_tdata),
    .m_axis_tvalid(pp_tvalid),
    .m_axis_tready(pp_tready),
    .m_axis_tlast(pp_tlast),
    .m_axis_tuser(pp_tuser)
);

axis_eth_fcs_insert #(
    .ENABLE_PADDING(1),
    .MIN_FRAME_LENGTH(MIN_FRAME_LENGTH)
) fcs_inst (
    .clk(clk),
    .rst(rst),
    .s_axis_tdata(pp_tdata),
    .s_axis_tvalid(pp_tvalid),
    .s_axis_tready(pp_tready),
    .s_axis_tlast(pp_tlast),
    .s_axis_tuser(pp_tuser),
    .m_axis_tdata(m_axis_tdata),
    .m_axis_tvalid(m_axis_tvalid),
    .m_axis_tready(m_axis_tready),
    .m_axis_tlast(m_axis_tlast),
    .m_axis_tuser(m_axis_tuser),
    .busy(busy)
);

endmodule

`resetall
