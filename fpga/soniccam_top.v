// SonicCam-64 Cyclone IV E (EP4CE10E22I7N) Gateware
// - 49.152 MHz osc -> exact 3.072 MHz 50% duty PDM clock -> CDCLVC1108PWR -> 64x SPH0641LM4H-1
// - 64-channel DDR PDM capture (MK1..MK64 order matching docs/soniccam64_acoular_micgeom.xml)
// - 4-lane time-multiplexed 3rd-order CIC decimator (R=32 -> 96 kS/s, R=64 -> 48 kS/s)
// - 16 KB dual-clock async FIFO (49.152 MHz -> 60 MHz FT_CLKOUT) -> FT232HL Sync FT245 FIFO
// - SPI slave (Mode 0) for RP2040 control, 60 MHz clock-frequency check, and 64-mic health mask

`default_nettype none

module soniccam_top (
    input  wire        osc_49m152,
    output reg         pdm_clk_out,
    input  wire [31:0] pdm_d,

    // FT232HL Synchronous FT245 FIFO
    input  wire        ft_clkout,
    output reg  [7:0]  ft_d = 8'd0,
    input  wire        ft_rxf_n,
    input  wire        ft_txe_n,
    output wire        ft_rd_n,
    output reg         ft_wr_n = 1'b1,
    output wire        ft_oe_n,
    output wire        ft_siwu_n,

    // RP2040 Control SPI (Mode 0)
    input  wire        spi_cs_n,
    input  wire        spi_sck,
    input  wire        spi_mosi,
    output reg         spi_miso,

    input  wire        ext_trig
);

    // Unused FTDI control lines held inactive (TX-only FPGA -> Host streamer)
    assign ft_rd_n   = 1'b1;
    assign ft_oe_n   = 1'b1;
    assign ft_siwu_n = 1'b1;

    // -------------------------------------------------------------------------
    // Power-on reset in 49.152 MHz domain
    // -------------------------------------------------------------------------
    reg [7:0] por_cnt = 8'd0;
    wire rst_n = (por_cnt == 8'hFF);
    always @(posedge osc_49m152) begin
        if (!rst_n)
            por_cnt <= por_cnt + 8'd1;
    end

    // -------------------------------------------------------------------------
    // SPI Control Registers (Mode 0, synchronized into osc_49m152)
    // 24-bit transaction: [23]=write, [22:16]=addr, [15:0]=wdata (MSB first)
    // -------------------------------------------------------------------------
    reg [2:0] sck_sync  = 3'b000;
    reg [2:0] cs_sync   = 3'b111;
    reg [1:0] mosi_sync = 2'b00;
    always @(posedge osc_49m152) begin
        sck_sync  <= {sck_sync[1:0],  spi_sck};
        cs_sync   <= {cs_sync[1:0],   spi_cs_n};
        mosi_sync <= {mosi_sync[0],   spi_mosi};
    end
    wire sck_rise = (sck_sync[2:1] == 2'b01);
    wire sck_fall = (sck_sync[2:1] == 2'b10);
    wire cs_low   = ~cs_sync[1];
    wire cs_fall  = (cs_sync[2:1] == 2'b10);

    reg        reg_stream_en  = 1'b0;
    reg [1:0]  reg_mode       = 2'd0; // 0=96k CIC, 1=48k CIC, 2=96k test pattern
    reg [2:0]  reg_gain_shift = 3'd2; // default x4 digital gain for quiet room bring-up
    reg        clear_stats_p  = 1'b0;

    // Status & diagnostics registers
    reg [15:0] frame_cnt      = 16'd0;
    reg [15:0] overrun_cnt    = 16'd0;
    reg [15:0] ft_clk_khz     = 16'd0;
    reg [63:0] mic_alive_mask = 64'd0;
    reg        ft_txe_sync1   = 1'b1;
    reg        ft_txe_sync2   = 1'b1;
    wire       fifo_empty_w;
    wire       fifo_full_w;

    always @(posedge osc_49m152) begin
        ft_txe_sync1 <= ft_txe_n;
        ft_txe_sync2 <= ft_txe_sync1;
    end

    // Measure FT_CLKOUT frequency: toggle bit every 16 ft_clkout ticks, count in 1ms (49152 ticks)
    reg [3:0] ft_div16 = 4'd0;
    always @(posedge ft_clkout) begin
        ft_div16 <= ft_div16 + 4'd1;
    end
    reg [2:0] ft_tog_sync = 3'd0;
    reg [15:0] ms_timer   = 16'd0;
    reg [15:0] ft_edge_acc = 16'd0;
    always @(posedge osc_49m152) begin
        ft_tog_sync <= {ft_tog_sync[1:0], ft_div16[3]};
        if (ms_timer == 16'd49151) begin
            ms_timer    <= 16'd0;
            // Each edge of ft_div16[3] = 8 ft_clkout cycles.
            // Over 1 ms, edges * 8 = kHz!
            ft_clk_khz  <= {ft_edge_acc[12:0], 3'b000};
            ft_edge_acc <= 16'd0;
        end else begin
            ms_timer <= ms_timer + 16'd1;
            if (ft_tog_sync[2] ^ ft_tog_sync[1])
                ft_edge_acc <= ft_edge_acc + 16'd1;
        end
    end

    reg [4:0]  spi_bit_cnt = 5'd0;
    reg [23:0] spi_rx_sh   = 24'd0;
    reg [15:0] spi_tx_sh   = 16'd0;
    reg [6:0]  spi_addr    = 7'd0;
    reg        spi_is_wr   = 1'b0;

    wire [6:0] spi_addr_now = {spi_rx_sh[5:0], mosi_sync[1]};
    reg [15:0] spi_rd_mux;
    always @(*) begin
        case (spi_addr_now)
            7'h00: spi_rd_mux = 16'h5C64; // Magic ID: SonicCam-64
            7'h01: spi_rd_mux = {9'd0, reg_gain_shift, 1'b0, reg_mode, reg_stream_en};
            7'h02: spi_rd_mux = {(ft_clk_khz > 16'd10000), ft_txe_sync2, fifo_full_w, fifo_empty_w, 11'd0, ext_trig};
            7'h03: spi_rd_mux = frame_cnt;
            7'h04: spi_rd_mux = overrun_cnt;
            7'h05: spi_rd_mux = ft_clk_khz;
            7'h08: spi_rd_mux = mic_alive_mask[15:0];
            7'h09: spi_rd_mux = mic_alive_mask[31:16];
            7'h0A: spi_rd_mux = mic_alive_mask[47:32];
            7'h0B: spi_rd_mux = mic_alive_mask[63:48];
            default: spi_rd_mux = 16'hDEAD;
        endcase
    end

    always @(posedge osc_49m152) begin
        clear_stats_p <= 1'b0;
        if (!rst_n || !cs_low) begin
            spi_bit_cnt <= 5'd0;
            spi_miso    <= 1'b0;
        end else if (cs_fall) begin
            spi_bit_cnt <= 5'd0;
            spi_miso    <= 1'b0;
        end else begin
            if (sck_rise) begin
                spi_rx_sh <= {spi_rx_sh[22:0], mosi_sync[1]};
                if (spi_bit_cnt == 5'd7) begin
                    spi_is_wr <= spi_rx_sh[6];
                    spi_addr  <= spi_addr_now;
                    spi_tx_sh <= spi_rd_mux;
                end else if (spi_bit_cnt == 5'd23) begin
                    if (spi_is_wr) begin
                        case (spi_addr)
                            7'h01: begin
                                reg_stream_en  <= mosi_sync[1];
                                reg_mode       <= spi_rx_sh[1:0]; // bits [2:1]
                                clear_stats_p  <= spi_rx_sh[2];   // bit 3
                                reg_gain_shift <= spi_rx_sh[5:3]; // bits [6:4]
                            end
                            default: ;
                        endcase
                    end
                end
                spi_bit_cnt <= spi_bit_cnt + 5'd1;
            end
            if (sck_fall) begin
                if (spi_bit_cnt >= 5'd8 && spi_bit_cnt <= 5'd23) begin
                    spi_miso  <= spi_tx_sh[15];
                    spi_tx_sh <= {spi_tx_sh[14:0], 1'b0};
                end else begin
                    spi_miso <= 1'b0;
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // PDM Clock (3.072 MHz) & 64-Channel DDR Capture
    // clk_div = 0..15 at 49.152 MHz:
    //   0..7  -> pdm_clk_out = 0 (even mics MK2,4..64 valid; sample at clk_div=7)
    //   8..15 -> pdm_clk_out = 1 (odd  mics MK1,3..63 valid; sample at clk_div=15)
    // -------------------------------------------------------------------------
    reg [3:0]  clk_div = 4'd0;
    reg [31:0] pdm_d_s1 = 32'd0;
    reg [31:0] pdm_d_s2 = 32'd0;
    reg [31:0] pdm_even_cap = 32'd0;
    reg [63:0] pdm_bits = 64'd0;
    reg        pdm_sample_strobe = 1'b0;

    // 64-mic toggle-activity monitor (refreshes every ~10 ms = 32768 PDM ticks)
    reg [63:0] mic_seen_0 = 64'd0;
    reg [63:0] mic_seen_1 = 64'd0;
    reg [14:0] mic_win_cnt = 15'd0;

    integer mi;
    always @(posedge osc_49m152) begin
        if (!rst_n) begin
            clk_div <= 4'd0;
            pdm_clk_out <= 1'b0;
            pdm_sample_strobe <= 1'b0;
            mic_seen_0 <= 64'd0;
            mic_seen_1 <= 64'd0;
            mic_win_cnt <= 15'd0;
            mic_alive_mask <= 64'd0;
        end else begin
            clk_div <= clk_div + 4'd1;
            pdm_clk_out <= clk_div[3];
            pdm_d_s1 <= pdm_d;
            pdm_d_s2 <= pdm_d_s1;
            pdm_sample_strobe <= 1'b0;

            if (clk_div == 4'd7) begin
                pdm_even_cap <= pdm_d_s2;
            end else if (clk_div == 4'd15) begin
                for (mi = 0; mi < 32; mi = mi + 1) begin
                    pdm_bits[2*mi]     <= pdm_d_s2[mi];     // Odd  MK{2*mi+1}, SEL=GND (CLK=1)
                    pdm_bits[2*mi + 1] <= pdm_even_cap[mi]; // Even MK{2*mi+2}, SEL=3V3 (CLK=0)
                end
                pdm_sample_strobe <= 1'b1;
            end

            if (pdm_sample_strobe) begin
                if (mic_win_cnt == 15'h7FFF) begin
                    mic_alive_mask <= mic_seen_0 & mic_seen_1;
                    mic_seen_0 <= ~pdm_bits;
                    mic_seen_1 <= pdm_bits;
                    mic_win_cnt <= 15'd0;
                end else begin
                    mic_seen_0 <= mic_seen_0 | (~pdm_bits);
                    mic_seen_1 <= mic_seen_1 | pdm_bits;
                    mic_win_cnt <= mic_win_cnt + 15'd1;
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // 4-Lane Time-Multiplexed 3rd-Order CIC Decimator (64 channels total)
    // Each lane handles 16 channels sequentially on slot = clk_div (0..15).
    // Lane L (0..3) processes channel ch = L*16 + slot.
    // R = 32 (96 kS/s) when reg_mode != 1; R = 64 (48 kS/s) when reg_mode == 1.
    // Signed 19-bit arithmetic prevents overflow for N=3 up to R=64 (64^3 = 262,144 < 2^18).
    // -------------------------------------------------------------------------
    reg [5:0] decim_cnt = 6'd0;
    wire [5:0] decim_max = (reg_mode == 2'd1) ? 6'd63 : 6'd31;
    wire decim_tick = (decim_cnt == decim_max);

    always @(posedge osc_49m152) begin
        if (!rst_n) begin
            decim_cnt <= 6'd0;
        end else if (clk_div == 4'd15) begin
            if (decim_tick)
                decim_cnt <= 6'd0;
            else
                decim_cnt <= decim_cnt + 6'd1;
        end
    end

    // Sample buffer holding latest 64x signed 16-bit PCM outputs (4 separate 16-entry lane RAMs)
    wire [15:0] lane_rd_word [0:3];
    reg         pcm_frame_ready = 1'b0;

    wire [3:0] slot = clk_div; // 0..15 during every PDM sample period!
    wire [5:0] cur_ch;

    genvar L;
    generate
        for (L = 0; L < 4; L = L + 1) begin : gen_cic_lane
            reg signed [18:0] int1_ram  [0:15];
            reg signed [18:0] int2_ram  [0:15];
            reg signed [18:0] int3_ram  [0:15];
            reg signed [18:0] comb1_ram [0:15];
            reg signed [18:0] comb2_ram [0:15];
            reg signed [18:0] comb3_ram [0:15];
            reg        [15:0] pcm_lane  [0:15];

            wire [5:0] lane_ch_idx = {L[1:0], slot};
            wire pdm_bit_cur = pdm_bits[lane_ch_idx];
            wire signed [18:0] x_in = pdm_bit_cur ? 19'sd1 : -19'sd1;

            wire signed [18:0] i1_next = int1_ram[slot] + x_in;
            wire signed [18:0] i2_next = int2_ram[slot] + i1_next;
            wire signed [18:0] i3_next = int3_ram[slot] + i2_next;

            wire signed [18:0] c1_val = i3_next - comb1_ram[slot];
            wire signed [18:0] c2_val = c1_val  - comb2_ram[slot];
            wire signed [18:0] c3_val = c2_val  - comb3_ram[slot];

            // Scale to signed 16-bit: for R=32 peak=32768 (shift 0), for R=64 peak=262144 (shift 3)
            wire signed [18:0] c3_norm = (reg_mode == 2'd1) ? (c3_val >>> 3) : c3_val;
            wire signed [22:0] c3_gain = $signed({{4{c3_norm[18]}}, c3_norm}) <<< reg_gain_shift;
            wire signed [15:0] c3_sat  = (c3_gain > 23'sd32767)  ? 16'sd32767  :
                                         (c3_gain < -23'sd32768) ? -16'sd32768 :
                                         c3_gain[15:0];

            always @(posedge osc_49m152) begin
                int1_ram[slot] <= i1_next;
                int2_ram[slot] <= i2_next;
                int3_ram[slot] <= i3_next;
                if (decim_tick) begin
                    comb1_ram[slot] <= i3_next;
                    comb2_ram[slot] <= c1_val;
                    comb3_ram[slot] <= c2_val;
                    pcm_lane[slot]  <= c3_sat;
                end
            end

            assign lane_rd_word[L] = pcm_lane[cur_ch[3:0]];
        end
    endgenerate

    always @(posedge osc_49m152) begin
        if (!rst_n)
            pcm_frame_ready <= 1'b0;
        else
            pcm_frame_ready <= (clk_div == 4'd15) && decim_tick;
    end

    // -------------------------------------------------------------------------
    // Frame Serializer -> 16 KB Dual-Clock Async FIFO (49.152 MHz -> 60 MHz)
    // Frame format (132 bytes):
    //   [0]=0xAA, [1]=0x55, [2]=seq[7:0], [3]=seq[15:8],
    //   [4+2*k]=ch_k[7:0], [5+2*k]=ch_k[15:8]  for k=0..63
    // -------------------------------------------------------------------------
    localparam FIFO_AW = 14; // 16384 bytes = 124 frames (~1.3 ms at 96 kS/s)
    localparam FIFO_DEPTH = (1 << FIFO_AW);

    wire [FIFO_AW:0] fifo_used_w;
    wire [FIFO_AW:0] fifo_free_w = FIFO_DEPTH[FIFO_AW:0] - fifo_used_w;
    reg              fifo_wr_en  = 1'b0;
    reg  [7:0]       fifo_wr_data = 8'd0;

    reg        tx_active  = 1'b0;
    reg [7:0]  tx_idx     = 8'd0; // 0..131
    reg [15:0] tx_seq     = 16'd0;

    wire [6:0]  cur_ch_full = tx_idx[7:1] - 7'd2; // 0..63 for tx_idx = 4..131
    assign      cur_ch      = cur_ch_full[5:0];
    wire [15:0] pcm_cur     = lane_rd_word[cur_ch[5:4]];
    wire [15:0] cur_word    = (reg_mode == 2'd2) ? {tx_seq[7:0], 2'b00, cur_ch} : pcm_cur;

    always @(posedge osc_49m152) begin
        if (!rst_n || clear_stats_p) begin
            tx_active   <= 1'b0;
            tx_idx      <= 8'd0;
            tx_seq      <= 16'd0;
            frame_cnt   <= 16'd0;
            overrun_cnt <= 16'd0;
            fifo_wr_en  <= 1'b0;
        end else begin
            fifo_wr_en <= 1'b0;

            if (pcm_frame_ready && reg_stream_en) begin
                if (!tx_active && (fifo_free_w >= 15'd134)) begin
                    tx_active <= 1'b1;
                    tx_idx    <= 8'd0;
                    tx_seq    <= frame_cnt;
                    frame_cnt <= frame_cnt + 16'd1;
                end else begin
                    overrun_cnt <= overrun_cnt + 16'd1;
                end
            end else if (tx_active) begin
                fifo_wr_en <= 1'b1;
                case (tx_idx)
                    8'd0: fifo_wr_data <= 8'hAA;
                    8'd1: fifo_wr_data <= 8'h55;
                    8'd2: fifo_wr_data <= tx_seq[7:0];
                    8'd3: fifo_wr_data <= tx_seq[15:8];
                    default: fifo_wr_data <= tx_idx[0] ? cur_word[15:8] : cur_word[7:0];
                endcase

                if (tx_idx == 8'd131) begin
                    tx_active <= 1'b0;
                    tx_idx    <= 8'd0;
                end else begin
                    tx_idx <= tx_idx + 8'd1;
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // Dual-Clock Async FIFO (16 KB in M9K RAM, Gray-coded pointers)
    // -------------------------------------------------------------------------
    wire       fifo_rd_en;
    wire [7:0] fifo_rd_data;
    wire       fifo_rd_empty;

    async_fifo #(
        .DW(8),
        .AW(FIFO_AW)
    ) u_tx_fifo (
        .wr_clk   (osc_49m152),
        .wr_rst_n (rst_n),
        .wr_en    (fifo_wr_en),
        .wr_data  (fifo_wr_data),
        .wr_full  (fifo_full_w),
        .wr_used  (fifo_used_w),

        .rd_clk   (ft_clkout),
        .rd_rst_n (rst_n),
        .rd_en    (fifo_rd_en),
        .rd_data  (fifo_rd_data),
        .rd_empty (fifo_rd_empty)
    );
    assign fifo_empty_w = fifo_rd_empty;

    // -------------------------------------------------------------------------
    // FT232HL Synchronous FT245 FIFO Transmitter (60 MHz ft_clkout domain)
    // 100% registered ft_d and ft_wr_n (zero combinational TXE# -> WR# path!).
    // 2-stage output pipeline guarantees zero dropped or duplicated bytes even
    // when ft_txe_n toggles on arbitrary cycles.
    // -------------------------------------------------------------------------
    reg       stage_valid = 1'b0; // ft_d holds a valid byte waiting to be accepted
    reg       ram_valid   = 1'b0; // async_fifo registered rd_data holds a valid prefetched byte
    reg       skid_valid  = 1'b0;
    reg [7:0] skid_data   = 8'd0;

    // A byte on ft_d is accepted by FT232H on the rising edge of ft_clkout iff
    // both ft_wr_n == 0 AND ft_txe_n == 0 at that rising edge!
    wire byte_accepted = (!ft_wr_n) && (!ft_txe_n);

    // Pop from RAM whenever we can accept another byte into our 2-slot output buffer
    wire can_pop_ram = (!fifo_rd_empty) && (!skid_valid) && (!ram_valid || byte_accepted || !stage_valid);
    assign fifo_rd_en = can_pop_ram;

    always @(posedge ft_clkout) begin
        // RAM output latency = 1 clock after fifo_rd_en
        // Priority to feed ft_d: skid_data -> fifo_rd_data (when ram_valid)
        if (!stage_valid || byte_accepted) begin
            if (skid_valid) begin
                ft_d        <= skid_data;
                stage_valid <= 1'b1;
                ft_wr_n     <= 1'b0;
                skid_valid  <= 1'b0;
                if (ram_valid) begin
                    skid_data  <= fifo_rd_data;
                    skid_valid <= 1'b1;
                end
            end else if (ram_valid) begin
                ft_d        <= fifo_rd_data;
                stage_valid <= 1'b1;
                ft_wr_n     <= 1'b0;
            end else begin
                stage_valid <= 1'b0;
                ft_wr_n     <= 1'b1;
            end
        end else begin
            // ft_d held (TXE# was 1); stash incoming ram_valid byte into skid register
            if (ram_valid) begin
                skid_data  <= fifo_rd_data;
                skid_valid <= 1'b1;
            end
            // Keep ft_wr_n asserted (0) while stage_valid so FT232H latches on the
            // very first edge where ft_txe_n returns to 0!
            ft_wr_n <= 1'b0;
        end

        ram_valid <= fifo_rd_en;
    end

endmodule


// -----------------------------------------------------------------------------
// Standard Dual-Clock Async FIFO with Gray-coded pointers & M9K RAM inference
// -----------------------------------------------------------------------------
module async_fifo #(
    parameter DW = 8,
    parameter AW = 14
) (
    input  wire          wr_clk,
    input  wire          wr_rst_n,
    input  wire          wr_en,
    input  wire [DW-1:0] wr_data,
    output wire          wr_full,
    output wire [AW:0]   wr_used,

    input  wire          rd_clk,
    input  wire          rd_rst_n,
    input  wire          rd_en,
    output reg  [DW-1:0] rd_data,
    output wire          rd_empty
);
    localparam DEPTH = (1 << AW);

    (* ramstyle = "M9K" *) reg [DW-1:0] mem [0:DEPTH-1];

    reg [AW:0] wr_bin = 0, wr_gray = 0;
    reg [AW:0] rd_bin = 0, rd_gray = 0;

    reg [AW:0] rd_gray_w1 = 0, rd_gray_w2 = 0;
    reg [AW:0] wr_gray_r1 = 0, wr_gray_r2 = 0;

    function [AW:0] bin2gray(input [AW:0] b);
        bin2gray = b ^ (b >> 1);
    endfunction

    function [AW:0] gray2bin(input [AW:0] g);
        integer i;
        begin
            gray2bin[AW] = g[AW];
            for (i = AW - 1; i >= 0; i = i - 1)
                gray2bin[i] = gray2bin[i+1] ^ g[i];
        end
    endfunction

    // Write clock domain
    wire [AW:0] wr_bin_next  = wr_bin + ((wr_en && !wr_full) ? {{AW{1'b0}}, 1'b1} : {(AW+1){1'b0}});
    wire [AW:0] wr_gray_next = bin2gray(wr_bin_next);
    wire [AW:0] rd_bin_in_w  = gray2bin(rd_gray_w2);

    assign wr_used = wr_bin - rd_bin_in_w;
    assign wr_full = (wr_gray_next == {~rd_gray_w2[AW:AW-1], rd_gray_w2[AW-2:0]});

    always @(posedge wr_clk) begin
        if (!wr_rst_n) begin
            wr_bin     <= 0;
            wr_gray    <= 0;
            rd_gray_w1 <= 0;
            rd_gray_w2 <= 0;
        end else begin
            rd_gray_w1 <= rd_gray;
            rd_gray_w2 <= rd_gray_w1;
            if (wr_en && !wr_full) begin
                mem[wr_bin[AW-1:0]] <= wr_data;
                wr_bin  <= wr_bin_next;
                wr_gray <= wr_gray_next;
            end
        end
    end

    // Read clock domain
    reg rd_rst_s1 = 1'b0, rd_rst_s2 = 1'b0;
    always @(posedge rd_clk) begin
        rd_rst_s1 <= wr_rst_n;
        rd_rst_s2 <= rd_rst_s1;
    end

    wire [AW:0] rd_bin_next  = rd_bin + ((rd_en && !rd_empty) ? {{AW{1'b0}}, 1'b1} : {(AW+1){1'b0}});
    wire [AW:0] rd_gray_next = bin2gray(rd_bin_next);
    assign rd_empty = (rd_gray == wr_gray_r2);

    always @(posedge rd_clk) begin
        if (!rd_rst_s2) begin
            rd_bin     <= 0;
            rd_gray    <= 0;
            wr_gray_r1 <= 0;
            wr_gray_r2 <= 0;
            rd_data    <= 0;
        end else begin
            wr_gray_r1 <= wr_gray;
            wr_gray_r2 <= wr_gray_r1;
            if (rd_en && !rd_empty) begin
                rd_data <= mem[rd_bin[AW-1:0]];
                rd_bin  <= rd_bin_next;
                rd_gray <= rd_gray_next;
            end
        end
    end
endmodule

`default_nettype wire
