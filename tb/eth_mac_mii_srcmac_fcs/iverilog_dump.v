module iverilog_dump();
initial begin
    $dumpfile("eth_mac_mii_srcmac_fcs_loop.fst");
    $dumpvars(0, eth_mac_mii_srcmac_fcs_loop);
end
endmodule
