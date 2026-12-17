module iverilog_dump();
initial begin
    $dumpfile("eth_frame_editor_mii_loop.fst");
    $dumpvars(0, eth_frame_editor_mii_loop);
end
endmodule
