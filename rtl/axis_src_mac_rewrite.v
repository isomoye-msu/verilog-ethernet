// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

/*
 * AXI-Stream source-MAC rewriter (8-bit).
 *
 * Passes an Ethernet frame through unchanged, except that bytes 6..11 of each
 * frame (the source MAC) are replaced with new_src_mac. The frame on this
 * stream has no preamble and no FCS (the receive MAC strips them), so byte 0
 * is the first byte of the destination MAC.
 *
 * Place this after the MAC's receive AXI-Stream and before an FCS stage
 * (axis_eth_fcs_insert, see eth_frame_editor.v), which calculates a fresh FCS
 * over the changed bytes. This module only replaces bytes; it has no CRC logic.
 *
 * Settings are captured once per frame, when byte 0 is accepted, and held until
 * the frame ends. Changing enable or new_src_mac while a frame is passing takes
 * effect from the next frame, so every frame is edited with one consistent
 * setting and the output data stays stable while the output is stalled.
 *
 * A frame shorter than 12 bytes gets only the source-MAC bytes it actually has.
 * VLAN tags come after the source MAC, so they are not affected.
 */
module axis_src_mac_rewrite
(
    input  wire        clk,
    input  wire        rst,

    /*
     * Control (sampled at the start of each frame)
     */
    input  wire        enable,        // 0 = pass frames through unchanged
    input  wire [47:0] new_src_mac,   // first byte on the wire is [47:40]

    /*
     * AXI-Stream input
     */
    input  wire [7:0]  s_axis_tdata,
    input  wire        s_axis_tvalid,
    output wire        s_axis_tready,
    input  wire        s_axis_tlast,
    input  wire        s_axis_tuser,

    /*
     * AXI-Stream output
     */
    output wire [7:0]  m_axis_tdata,
    output wire        m_axis_tvalid,
    input  wire        m_axis_tready,
    output wire        m_axis_tlast,
    output wire        m_axis_tuser
);

// byte position within the current frame; saturates at 15 (past the MACs)
reg [3:0] byte_idx_reg = 4'd0;

// settings for the frame in progress, captured when byte 0 is accepted
// (byte 0 is never changed, so it does not need them)
reg        enable_reg = 1'b0;
reg [47:0] new_src_mac_reg = 48'd0;

wire in_src_mac = enable_reg && (byte_idx_reg >= 4'd6) && (byte_idx_reg <= 4'd11);

reg [7:0] new_byte;

always @* begin
    case (byte_idx_reg)
        4'd6:    new_byte = new_src_mac_reg[47:40];
        4'd7:    new_byte = new_src_mac_reg[39:32];
        4'd8:    new_byte = new_src_mac_reg[31:24];
        4'd9:    new_byte = new_src_mac_reg[23:16];
        4'd10:   new_byte = new_src_mac_reg[15:8];
        4'd11:   new_byte = new_src_mac_reg[7:0];
        default: new_byte = s_axis_tdata;
    endcase
end

assign s_axis_tready = m_axis_tready;
assign m_axis_tvalid = s_axis_tvalid;
assign m_axis_tlast  = s_axis_tlast;
assign m_axis_tuser  = s_axis_tuser;
assign m_axis_tdata  = in_src_mac ? new_byte : s_axis_tdata;

always @(posedge clk) begin
    if (rst) begin
        byte_idx_reg <= 4'd0;
        enable_reg <= 1'b0;
    end else if (s_axis_tvalid && s_axis_tready) begin
        if (byte_idx_reg == 4'd0) begin
            enable_reg <= enable;
            new_src_mac_reg <= new_src_mac;
        end
        if (s_axis_tlast) begin
            byte_idx_reg <= 4'd0;
        end else if (byte_idx_reg != 4'd15) begin
            byte_idx_reg <= byte_idx_reg + 4'd1;
        end
    end
end

endmodule

`resetall
