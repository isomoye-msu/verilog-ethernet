// Language: Verilog 2001

`resetall
`timescale 1ns / 1ps
`default_nettype none

/*
 * AXI-Stream payload patcher (8-bit).
 *
 * Passes an Ethernet frame through unchanged, except that up to 8 consecutive
 * bytes starting at patch_offset are replaced with patch_data. Byte 0 is the
 * first byte of the destination MAC (no preamble, no FCS on this stream).
 * Place this after axis_src_mac_rewrite and before the FCS insert stage; this
 * module has no CRC logic of its own.
 *
 * A request is carried out only if ALL of these hold; otherwise the frame
 * passes through unchanged (nothing is partly applied):
 *   - enable = 1
 *   - 1 <= patch_len <= 8
 *   - patch_offset >= 14         (bytes 0..13 = destination MAC, source MAC,
 *                                 EtherType are never touched)
 *   - patch_offset + patch_len <= 2047
 * Frames are counted up to byte 2046, which covers standard frames (up to
 * 1514 bytes without FCS) and VLAN-tagged frames. If the frame ends before the
 * patch window does, only the bytes that exist are replaced; no bytes are added.
 *
 * patch_data[7:0] lands at patch_offset, patch_data[15:8] at patch_offset+1,
 * and so on (first byte on the wire = lowest byte of patch_data).
 *
 * Settings are captured once per frame, when byte 0 is accepted, and held until
 * the frame ends. Changes made while a frame is passing take effect from the
 * next frame, so the output data stays stable while the output is stalled.
 *
 * Note: "payload" here means Ethernet bytes 14 onward. With a VLAN tag, bytes
 * 14..17 hold the tag and the inner EtherType; with IPv4/TCP/UDP, changing
 * payload bytes does not update those protocols' own checksums.
 */
module axis_payload_patch
(
    input  wire        clk,
    input  wire        rst,

    /*
     * Control (sampled at the start of each frame)
     */
    input  wire        enable,            // 0 = pass frames through unchanged
    input  wire [10:0] patch_offset,      // first byte index to replace (>= 14)
    input  wire [3:0]  patch_len,         // 1..8 bytes to replace (0 or > 8 = no patch)
    input  wire [63:0] patch_data,        // patch_data[7:0] lands at patch_offset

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

localparam [10:0] IDX_MAX = 11'd2047;   // counter saturates here; never patched

// byte position within the current frame
reg [10:0] byte_idx_reg = 11'd0;

// is the request on the inputs a valid one?
wire [11:0] req_end   = {1'b0, patch_offset} + {8'd0, patch_len};
wire        req_valid = enable &&
                        (patch_len != 4'd0) && (patch_len <= 4'd8) &&
                        (patch_offset >= 11'd14) &&
                        (req_end <= {1'b0, IDX_MAX});

// request for the frame in progress, captured when byte 0 is accepted
// (byte 0 is never changed, so it does not need them)
reg        valid_reg  = 1'b0;
reg [10:0] offset_reg = 11'd0;
reg [11:0] end_reg    = 12'd0;
reg [63:0] data_reg   = 64'd0;

wire [10:0] rel = byte_idx_reg - offset_reg;   // position within the patch window

// the byte_idx_reg >= 14 check is redundant with req_valid; kept as a second
// guard so the header can never be changed by this module
wire in_patch = valid_reg && (byte_idx_reg >= 11'd14) &&
                (byte_idx_reg >= offset_reg) && ({1'b0, byte_idx_reg} < end_reg);

reg [7:0] new_byte;

always @* begin
    case (rel[2:0])
        3'd0: new_byte = data_reg[7:0];
        3'd1: new_byte = data_reg[15:8];
        3'd2: new_byte = data_reg[23:16];
        3'd3: new_byte = data_reg[31:24];
        3'd4: new_byte = data_reg[39:32];
        3'd5: new_byte = data_reg[47:40];
        3'd6: new_byte = data_reg[55:48];
        3'd7: new_byte = data_reg[63:56];
    endcase
end

assign s_axis_tready = m_axis_tready;
assign m_axis_tvalid = s_axis_tvalid;
assign m_axis_tlast  = s_axis_tlast;
assign m_axis_tuser  = s_axis_tuser;
assign m_axis_tdata  = in_patch ? new_byte : s_axis_tdata;

always @(posedge clk) begin
    if (rst) begin
        byte_idx_reg <= 11'd0;
        valid_reg <= 1'b0;
    end else if (s_axis_tvalid && s_axis_tready) begin
        if (byte_idx_reg == 11'd0) begin
            valid_reg  <= req_valid;
            offset_reg <= patch_offset;
            end_reg    <= req_end;
            data_reg   <= patch_data;
        end
        if (s_axis_tlast) begin
            byte_idx_reg <= 11'd0;
        end else if (byte_idx_reg != IDX_MAX) begin
            byte_idx_reg <= byte_idx_reg + 11'd1;
        end
    end
end

endmodule

`resetall
