module iverilog_dump();
initial begin
    $dumpfile("axis_payload_patch.fst");
    $dumpvars(0, axis_payload_patch);
end
endmodule
