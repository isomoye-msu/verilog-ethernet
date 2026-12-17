module iverilog_dump();
initial begin
    $dumpfile("axis_src_mac_rewrite.fst");
    $dumpvars(0, axis_src_mac_rewrite);
end
endmodule
