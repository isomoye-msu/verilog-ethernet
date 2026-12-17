module iverilog_dump();
initial begin
    $dumpfile("axis_gmii_tx.fst");
    $dumpvars(0, axis_gmii_tx);
end
endmodule
