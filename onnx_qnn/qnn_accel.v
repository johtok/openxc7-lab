`default_nettype none
// Auto-generated from qnn_digits.onnx by onnx_qnn/onnx_to_verilog.py
// Architecture: 64 -> 15 (ReLU+Clip UINT2) -> 10 (ArgMax)
// ZERO manual DSP48E1 instantiations or pragmas — packed by xilinx_dsp_pack.so!
module qnn_accel (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    input  wire [3:0]  sample_idx,
    output reg  [3:0]  pred_class = 4'd0,
    output reg  [15:0] logit_sig  = 16'd0,
    output reg         done       = 1'b0
);
    // State machine: IDLE(0) -> L1(1) -> ACT(2) -> L2(3) -> ARGMAX(4) -> DONE(5)
    localparam [2:0] S_IDLE=0, S_L1=1, S_ACT=2, S_L2=3, S_ARG=4, S_DONE=5;
    reg [2:0] state = S_IDLE;
    reg [6:0] step  = 7'd0;

    // Embedded held-out test digit ROM (16 samples x 64 UINT2 pixels)
    reg [1:0] cur_pix;
    always @(*) begin
        case ({sample_idx, step[5:0]})
            10'd0: cur_pix = 2'd0;
            10'd1: cur_pix = 2'd0;
            10'd2: cur_pix = 2'd1;
            10'd3: cur_pix = 2'd3;
            10'd4: cur_pix = 2'd3;
            10'd5: cur_pix = 2'd1;
            10'd6: cur_pix = 2'd0;
            10'd7: cur_pix = 2'd0;
            10'd8: cur_pix = 2'd0;
            10'd9: cur_pix = 2'd0;
            10'd10: cur_pix = 2'd2;
            10'd11: cur_pix = 2'd3;
            10'd12: cur_pix = 2'd2;
            10'd13: cur_pix = 2'd3;
            10'd14: cur_pix = 2'd0;
            10'd15: cur_pix = 2'd0;
            10'd16: cur_pix = 2'd0;
            10'd17: cur_pix = 2'd0;
            10'd18: cur_pix = 2'd2;
            10'd19: cur_pix = 2'd0;
            10'd20: cur_pix = 2'd0;
            10'd21: cur_pix = 2'd2;
            10'd22: cur_pix = 2'd1;
            10'd23: cur_pix = 2'd0;
            10'd24: cur_pix = 2'd0;
            10'd25: cur_pix = 2'd1;
            10'd26: cur_pix = 2'd1;
            10'd27: cur_pix = 2'd0;
            10'd28: cur_pix = 2'd0;
            10'd29: cur_pix = 2'd1;
            10'd30: cur_pix = 2'd1;
            10'd31: cur_pix = 2'd0;
            10'd32: cur_pix = 2'd0;
            10'd33: cur_pix = 2'd1;
            10'd34: cur_pix = 2'd2;
            10'd35: cur_pix = 2'd0;
            10'd36: cur_pix = 2'd0;
            10'd37: cur_pix = 2'd1;
            10'd38: cur_pix = 2'd1;
            10'd39: cur_pix = 2'd0;
            10'd40: cur_pix = 2'd0;
            10'd41: cur_pix = 2'd1;
            10'd42: cur_pix = 2'd2;
            10'd43: cur_pix = 2'd0;
            10'd44: cur_pix = 2'd0;
            10'd45: cur_pix = 2'd3;
            10'd46: cur_pix = 2'd0;
            10'd47: cur_pix = 2'd0;
            10'd48: cur_pix = 2'd0;
            10'd49: cur_pix = 2'd0;
            10'd50: cur_pix = 2'd3;
            10'd51: cur_pix = 2'd3;
            10'd52: cur_pix = 2'd3;
            10'd53: cur_pix = 2'd2;
            10'd54: cur_pix = 2'd0;
            10'd55: cur_pix = 2'd0;
            10'd56: cur_pix = 2'd0;
            10'd57: cur_pix = 2'd0;
            10'd58: cur_pix = 2'd1;
            10'd59: cur_pix = 2'd2;
            10'd60: cur_pix = 2'd2;
            10'd61: cur_pix = 2'd0;
            10'd62: cur_pix = 2'd0;
            10'd63: cur_pix = 2'd0;
            10'd64: cur_pix = 2'd0;
            10'd65: cur_pix = 2'd0;
            10'd66: cur_pix = 2'd1;
            10'd67: cur_pix = 2'd2;
            10'd68: cur_pix = 2'd2;
            10'd69: cur_pix = 2'd1;
            10'd70: cur_pix = 2'd0;
            10'd71: cur_pix = 2'd0;
            10'd72: cur_pix = 2'd0;
            10'd73: cur_pix = 2'd0;
            10'd74: cur_pix = 2'd2;
            10'd75: cur_pix = 2'd3;
            10'd76: cur_pix = 2'd3;
            10'd77: cur_pix = 2'd3;
            10'd78: cur_pix = 2'd0;
            10'd79: cur_pix = 2'd0;
            10'd80: cur_pix = 2'd0;
            10'd81: cur_pix = 2'd0;
            10'd82: cur_pix = 2'd2;
            10'd83: cur_pix = 2'd3;
            10'd84: cur_pix = 2'd3;
            10'd85: cur_pix = 2'd2;
            10'd86: cur_pix = 2'd0;
            10'd87: cur_pix = 2'd0;
            10'd88: cur_pix = 2'd0;
            10'd89: cur_pix = 2'd0;
            10'd90: cur_pix = 2'd1;
            10'd91: cur_pix = 2'd3;
            10'd92: cur_pix = 2'd3;
            10'd93: cur_pix = 2'd2;
            10'd94: cur_pix = 2'd0;
            10'd95: cur_pix = 2'd0;
            10'd96: cur_pix = 2'd0;
            10'd97: cur_pix = 2'd0;
            10'd98: cur_pix = 2'd0;
            10'd99: cur_pix = 2'd3;
            10'd100: cur_pix = 2'd3;
            10'd101: cur_pix = 2'd2;
            10'd102: cur_pix = 2'd0;
            10'd103: cur_pix = 2'd0;
            10'd104: cur_pix = 2'd0;
            10'd105: cur_pix = 2'd0;
            10'd106: cur_pix = 2'd0;
            10'd107: cur_pix = 2'd3;
            10'd108: cur_pix = 2'd3;
            10'd109: cur_pix = 2'd3;
            10'd110: cur_pix = 2'd0;
            10'd111: cur_pix = 2'd0;
            10'd112: cur_pix = 2'd0;
            10'd113: cur_pix = 2'd0;
            10'd114: cur_pix = 2'd0;
            10'd115: cur_pix = 2'd3;
            10'd116: cur_pix = 2'd3;
            10'd117: cur_pix = 2'd2;
            10'd118: cur_pix = 2'd0;
            10'd119: cur_pix = 2'd0;
            10'd120: cur_pix = 2'd0;
            10'd121: cur_pix = 2'd0;
            10'd122: cur_pix = 2'd0;
            10'd123: cur_pix = 2'd2;
            10'd124: cur_pix = 2'd2;
            10'd125: cur_pix = 2'd0;
            10'd126: cur_pix = 2'd0;
            10'd127: cur_pix = 2'd0;
            10'd128: cur_pix = 2'd0;
            10'd129: cur_pix = 2'd1;
            10'd130: cur_pix = 2'd3;
            10'd131: cur_pix = 2'd3;
            10'd132: cur_pix = 2'd0;
            10'd133: cur_pix = 2'd0;
            10'd134: cur_pix = 2'd0;
            10'd135: cur_pix = 2'd0;
            10'd136: cur_pix = 2'd0;
            10'd137: cur_pix = 2'd2;
            10'd138: cur_pix = 2'd3;
            10'd139: cur_pix = 2'd3;
            10'd140: cur_pix = 2'd1;
            10'd141: cur_pix = 2'd0;
            10'd142: cur_pix = 2'd0;
            10'd143: cur_pix = 2'd0;
            10'd144: cur_pix = 2'd0;
            10'd145: cur_pix = 2'd2;
            10'd146: cur_pix = 2'd2;
            10'd147: cur_pix = 2'd2;
            10'd148: cur_pix = 2'd2;
            10'd149: cur_pix = 2'd0;
            10'd150: cur_pix = 2'd0;
            10'd151: cur_pix = 2'd0;
            10'd152: cur_pix = 2'd0;
            10'd153: cur_pix = 2'd0;
            10'd154: cur_pix = 2'd1;
            10'd155: cur_pix = 2'd2;
            10'd156: cur_pix = 2'd2;
            10'd157: cur_pix = 2'd0;
            10'd158: cur_pix = 2'd0;
            10'd159: cur_pix = 2'd0;
            10'd160: cur_pix = 2'd0;
            10'd161: cur_pix = 2'd0;
            10'd162: cur_pix = 2'd0;
            10'd163: cur_pix = 2'd3;
            10'd164: cur_pix = 2'd2;
            10'd165: cur_pix = 2'd0;
            10'd166: cur_pix = 2'd0;
            10'd167: cur_pix = 2'd0;
            10'd168: cur_pix = 2'd0;
            10'd169: cur_pix = 2'd0;
            10'd170: cur_pix = 2'd1;
            10'd171: cur_pix = 2'd3;
            10'd172: cur_pix = 2'd2;
            10'd173: cur_pix = 2'd1;
            10'd174: cur_pix = 2'd1;
            10'd175: cur_pix = 2'd0;
            10'd176: cur_pix = 2'd0;
            10'd177: cur_pix = 2'd0;
            10'd178: cur_pix = 2'd2;
            10'd179: cur_pix = 2'd3;
            10'd180: cur_pix = 2'd3;
            10'd181: cur_pix = 2'd3;
            10'd182: cur_pix = 2'd3;
            10'd183: cur_pix = 2'd0;
            10'd184: cur_pix = 2'd0;
            10'd185: cur_pix = 2'd0;
            10'd186: cur_pix = 2'd3;
            10'd187: cur_pix = 2'd3;
            10'd188: cur_pix = 2'd2;
            10'd189: cur_pix = 2'd2;
            10'd190: cur_pix = 2'd1;
            10'd191: cur_pix = 2'd0;
            10'd192: cur_pix = 2'd0;
            10'd193: cur_pix = 2'd0;
            10'd194: cur_pix = 2'd2;
            10'd195: cur_pix = 2'd3;
            10'd196: cur_pix = 2'd3;
            10'd197: cur_pix = 2'd1;
            10'd198: cur_pix = 2'd0;
            10'd199: cur_pix = 2'd0;
            10'd200: cur_pix = 2'd0;
            10'd201: cur_pix = 2'd2;
            10'd202: cur_pix = 2'd3;
            10'd203: cur_pix = 2'd2;
            10'd204: cur_pix = 2'd2;
            10'd205: cur_pix = 2'd3;
            10'd206: cur_pix = 2'd0;
            10'd207: cur_pix = 2'd0;
            10'd208: cur_pix = 2'd0;
            10'd209: cur_pix = 2'd1;
            10'd210: cur_pix = 2'd1;
            10'd211: cur_pix = 2'd0;
            10'd212: cur_pix = 2'd2;
            10'd213: cur_pix = 2'd2;
            10'd214: cur_pix = 2'd0;
            10'd215: cur_pix = 2'd0;
            10'd216: cur_pix = 2'd0;
            10'd217: cur_pix = 2'd0;
            10'd218: cur_pix = 2'd0;
            10'd219: cur_pix = 2'd2;
            10'd220: cur_pix = 2'd3;
            10'd221: cur_pix = 2'd1;
            10'd222: cur_pix = 2'd0;
            10'd223: cur_pix = 2'd0;
            10'd224: cur_pix = 2'd0;
            10'd225: cur_pix = 2'd0;
            10'd226: cur_pix = 2'd0;
            10'd227: cur_pix = 2'd2;
            10'd228: cur_pix = 2'd3;
            10'd229: cur_pix = 2'd2;
            10'd230: cur_pix = 2'd1;
            10'd231: cur_pix = 2'd0;
            10'd232: cur_pix = 2'd0;
            10'd233: cur_pix = 2'd0;
            10'd234: cur_pix = 2'd0;
            10'd235: cur_pix = 2'd0;
            10'd236: cur_pix = 2'd1;
            10'd237: cur_pix = 2'd2;
            10'd238: cur_pix = 2'd2;
            10'd239: cur_pix = 2'd0;
            10'd240: cur_pix = 2'd0;
            10'd241: cur_pix = 2'd0;
            10'd242: cur_pix = 2'd1;
            10'd243: cur_pix = 2'd0;
            10'd244: cur_pix = 2'd0;
            10'd245: cur_pix = 2'd2;
            10'd246: cur_pix = 2'd3;
            10'd247: cur_pix = 2'd0;
            10'd248: cur_pix = 2'd0;
            10'd249: cur_pix = 2'd0;
            10'd250: cur_pix = 2'd2;
            10'd251: cur_pix = 2'd3;
            10'd252: cur_pix = 2'd3;
            10'd253: cur_pix = 2'd3;
            10'd254: cur_pix = 2'd1;
            10'd255: cur_pix = 2'd0;
            10'd256: cur_pix = 2'd0;
            10'd257: cur_pix = 2'd0;
            10'd258: cur_pix = 2'd0;
            10'd259: cur_pix = 2'd0;
            10'd260: cur_pix = 2'd2;
            10'd261: cur_pix = 2'd0;
            10'd262: cur_pix = 2'd0;
            10'd263: cur_pix = 2'd0;
            10'd264: cur_pix = 2'd0;
            10'd265: cur_pix = 2'd0;
            10'd266: cur_pix = 2'd0;
            10'd267: cur_pix = 2'd2;
            10'd268: cur_pix = 2'd2;
            10'd269: cur_pix = 2'd0;
            10'd270: cur_pix = 2'd2;
            10'd271: cur_pix = 2'd0;
            10'd272: cur_pix = 2'd0;
            10'd273: cur_pix = 2'd0;
            10'd274: cur_pix = 2'd1;
            10'd275: cur_pix = 2'd2;
            10'd276: cur_pix = 2'd0;
            10'd277: cur_pix = 2'd0;
            10'd278: cur_pix = 2'd3;
            10'd279: cur_pix = 2'd0;
            10'd280: cur_pix = 2'd0;
            10'd281: cur_pix = 2'd0;
            10'd282: cur_pix = 2'd3;
            10'd283: cur_pix = 2'd2;
            10'd284: cur_pix = 2'd1;
            10'd285: cur_pix = 2'd2;
            10'd286: cur_pix = 2'd2;
            10'd287: cur_pix = 2'd0;
            10'd288: cur_pix = 2'd0;
            10'd289: cur_pix = 2'd2;
            10'd290: cur_pix = 2'd3;
            10'd291: cur_pix = 2'd3;
            10'd292: cur_pix = 2'd3;
            10'd293: cur_pix = 2'd3;
            10'd294: cur_pix = 2'd1;
            10'd295: cur_pix = 2'd0;
            10'd296: cur_pix = 2'd0;
            10'd297: cur_pix = 2'd0;
            10'd298: cur_pix = 2'd0;
            10'd299: cur_pix = 2'd0;
            10'd300: cur_pix = 2'd1;
            10'd301: cur_pix = 2'd3;
            10'd302: cur_pix = 2'd0;
            10'd303: cur_pix = 2'd0;
            10'd304: cur_pix = 2'd0;
            10'd305: cur_pix = 2'd0;
            10'd306: cur_pix = 2'd0;
            10'd307: cur_pix = 2'd0;
            10'd308: cur_pix = 2'd2;
            10'd309: cur_pix = 2'd2;
            10'd310: cur_pix = 2'd0;
            10'd311: cur_pix = 2'd0;
            10'd312: cur_pix = 2'd0;
            10'd313: cur_pix = 2'd0;
            10'd314: cur_pix = 2'd0;
            10'd315: cur_pix = 2'd0;
            10'd316: cur_pix = 2'd3;
            10'd317: cur_pix = 2'd2;
            10'd318: cur_pix = 2'd0;
            10'd319: cur_pix = 2'd0;
            10'd320: cur_pix = 2'd0;
            10'd321: cur_pix = 2'd0;
            10'd322: cur_pix = 2'd2;
            10'd323: cur_pix = 2'd2;
            10'd324: cur_pix = 2'd3;
            10'd325: cur_pix = 2'd2;
            10'd326: cur_pix = 2'd1;
            10'd327: cur_pix = 2'd0;
            10'd328: cur_pix = 2'd0;
            10'd329: cur_pix = 2'd0;
            10'd330: cur_pix = 2'd2;
            10'd331: cur_pix = 2'd1;
            10'd332: cur_pix = 2'd0;
            10'd333: cur_pix = 2'd1;
            10'd334: cur_pix = 2'd0;
            10'd335: cur_pix = 2'd0;
            10'd336: cur_pix = 2'd0;
            10'd337: cur_pix = 2'd0;
            10'd338: cur_pix = 2'd3;
            10'd339: cur_pix = 2'd0;
            10'd340: cur_pix = 2'd1;
            10'd341: cur_pix = 2'd0;
            10'd342: cur_pix = 2'd0;
            10'd343: cur_pix = 2'd0;
            10'd344: cur_pix = 2'd0;
            10'd345: cur_pix = 2'd1;
            10'd346: cur_pix = 2'd3;
            10'd347: cur_pix = 2'd3;
            10'd348: cur_pix = 2'd2;
            10'd349: cur_pix = 2'd3;
            10'd350: cur_pix = 2'd1;
            10'd351: cur_pix = 2'd0;
            10'd352: cur_pix = 2'd0;
            10'd353: cur_pix = 2'd0;
            10'd354: cur_pix = 2'd1;
            10'd355: cur_pix = 2'd0;
            10'd356: cur_pix = 2'd0;
            10'd357: cur_pix = 2'd2;
            10'd358: cur_pix = 2'd2;
            10'd359: cur_pix = 2'd0;
            10'd360: cur_pix = 2'd0;
            10'd361: cur_pix = 2'd0;
            10'd362: cur_pix = 2'd0;
            10'd363: cur_pix = 2'd0;
            10'd364: cur_pix = 2'd0;
            10'd365: cur_pix = 2'd2;
            10'd366: cur_pix = 2'd1;
            10'd367: cur_pix = 2'd0;
            10'd368: cur_pix = 2'd0;
            10'd369: cur_pix = 2'd1;
            10'd370: cur_pix = 2'd3;
            10'd371: cur_pix = 2'd0;
            10'd372: cur_pix = 2'd0;
            10'd373: cur_pix = 2'd3;
            10'd374: cur_pix = 2'd0;
            10'd375: cur_pix = 2'd0;
            10'd376: cur_pix = 2'd0;
            10'd377: cur_pix = 2'd0;
            10'd378: cur_pix = 2'd2;
            10'd379: cur_pix = 2'd3;
            10'd380: cur_pix = 2'd3;
            10'd381: cur_pix = 2'd1;
            10'd382: cur_pix = 2'd0;
            10'd383: cur_pix = 2'd0;
            10'd384: cur_pix = 2'd0;
            10'd385: cur_pix = 2'd0;
            10'd386: cur_pix = 2'd0;
            10'd387: cur_pix = 2'd2;
            10'd388: cur_pix = 2'd2;
            10'd389: cur_pix = 2'd0;
            10'd390: cur_pix = 2'd0;
            10'd391: cur_pix = 2'd0;
            10'd392: cur_pix = 2'd0;
            10'd393: cur_pix = 2'd0;
            10'd394: cur_pix = 2'd2;
            10'd395: cur_pix = 2'd2;
            10'd396: cur_pix = 2'd0;
            10'd397: cur_pix = 2'd0;
            10'd398: cur_pix = 2'd0;
            10'd399: cur_pix = 2'd0;
            10'd400: cur_pix = 2'd0;
            10'd401: cur_pix = 2'd0;
            10'd402: cur_pix = 2'd3;
            10'd403: cur_pix = 2'd1;
            10'd404: cur_pix = 2'd0;
            10'd405: cur_pix = 2'd0;
            10'd406: cur_pix = 2'd0;
            10'd407: cur_pix = 2'd0;
            10'd408: cur_pix = 2'd0;
            10'd409: cur_pix = 2'd1;
            10'd410: cur_pix = 2'd3;
            10'd411: cur_pix = 2'd2;
            10'd412: cur_pix = 2'd0;
            10'd413: cur_pix = 2'd0;
            10'd414: cur_pix = 2'd0;
            10'd415: cur_pix = 2'd0;
            10'd416: cur_pix = 2'd0;
            10'd417: cur_pix = 2'd1;
            10'd418: cur_pix = 2'd3;
            10'd419: cur_pix = 2'd3;
            10'd420: cur_pix = 2'd3;
            10'd421: cur_pix = 2'd2;
            10'd422: cur_pix = 2'd0;
            10'd423: cur_pix = 2'd0;
            10'd424: cur_pix = 2'd0;
            10'd425: cur_pix = 2'd1;
            10'd426: cur_pix = 2'd3;
            10'd427: cur_pix = 2'd0;
            10'd428: cur_pix = 2'd1;
            10'd429: cur_pix = 2'd2;
            10'd430: cur_pix = 2'd2;
            10'd431: cur_pix = 2'd0;
            10'd432: cur_pix = 2'd0;
            10'd433: cur_pix = 2'd0;
            10'd434: cur_pix = 2'd2;
            10'd435: cur_pix = 2'd2;
            10'd436: cur_pix = 2'd2;
            10'd437: cur_pix = 2'd2;
            10'd438: cur_pix = 2'd2;
            10'd439: cur_pix = 2'd0;
            10'd440: cur_pix = 2'd0;
            10'd441: cur_pix = 2'd0;
            10'd442: cur_pix = 2'd0;
            10'd443: cur_pix = 2'd2;
            10'd444: cur_pix = 2'd3;
            10'd445: cur_pix = 2'd3;
            10'd446: cur_pix = 2'd1;
            10'd447: cur_pix = 2'd0;
            10'd448: cur_pix = 2'd0;
            10'd449: cur_pix = 2'd0;
            10'd450: cur_pix = 2'd1;
            10'd451: cur_pix = 2'd3;
            10'd452: cur_pix = 2'd2;
            10'd453: cur_pix = 2'd2;
            10'd454: cur_pix = 2'd3;
            10'd455: cur_pix = 2'd0;
            10'd456: cur_pix = 2'd0;
            10'd457: cur_pix = 2'd0;
            10'd458: cur_pix = 2'd3;
            10'd459: cur_pix = 2'd1;
            10'd460: cur_pix = 2'd1;
            10'd461: cur_pix = 2'd3;
            10'd462: cur_pix = 2'd1;
            10'd463: cur_pix = 2'd0;
            10'd464: cur_pix = 2'd0;
            10'd465: cur_pix = 2'd0;
            10'd466: cur_pix = 2'd1;
            10'd467: cur_pix = 2'd0;
            10'd468: cur_pix = 2'd2;
            10'd469: cur_pix = 2'd1;
            10'd470: cur_pix = 2'd0;
            10'd471: cur_pix = 2'd0;
            10'd472: cur_pix = 2'd0;
            10'd473: cur_pix = 2'd0;
            10'd474: cur_pix = 2'd0;
            10'd475: cur_pix = 2'd0;
            10'd476: cur_pix = 2'd2;
            10'd477: cur_pix = 2'd0;
            10'd478: cur_pix = 2'd0;
            10'd479: cur_pix = 2'd0;
            10'd480: cur_pix = 2'd0;
            10'd481: cur_pix = 2'd0;
            10'd482: cur_pix = 2'd2;
            10'd483: cur_pix = 2'd3;
            10'd484: cur_pix = 2'd3;
            10'd485: cur_pix = 2'd2;
            10'd486: cur_pix = 2'd0;
            10'd487: cur_pix = 2'd0;
            10'd488: cur_pix = 2'd0;
            10'd489: cur_pix = 2'd1;
            10'd490: cur_pix = 2'd1;
            10'd491: cur_pix = 2'd3;
            10'd492: cur_pix = 2'd0;
            10'd493: cur_pix = 2'd1;
            10'd494: cur_pix = 2'd0;
            10'd495: cur_pix = 2'd0;
            10'd496: cur_pix = 2'd0;
            10'd497: cur_pix = 2'd0;
            10'd498: cur_pix = 2'd1;
            10'd499: cur_pix = 2'd1;
            10'd500: cur_pix = 2'd0;
            10'd501: cur_pix = 2'd0;
            10'd502: cur_pix = 2'd0;
            10'd503: cur_pix = 2'd0;
            10'd504: cur_pix = 2'd0;
            10'd505: cur_pix = 2'd0;
            10'd506: cur_pix = 2'd2;
            10'd507: cur_pix = 2'd1;
            10'd508: cur_pix = 2'd0;
            10'd509: cur_pix = 2'd0;
            10'd510: cur_pix = 2'd0;
            10'd511: cur_pix = 2'd0;
            10'd512: cur_pix = 2'd0;
            10'd513: cur_pix = 2'd0;
            10'd514: cur_pix = 2'd0;
            10'd515: cur_pix = 2'd2;
            10'd516: cur_pix = 2'd2;
            10'd517: cur_pix = 2'd0;
            10'd518: cur_pix = 2'd0;
            10'd519: cur_pix = 2'd0;
            10'd520: cur_pix = 2'd0;
            10'd521: cur_pix = 2'd0;
            10'd522: cur_pix = 2'd2;
            10'd523: cur_pix = 2'd3;
            10'd524: cur_pix = 2'd3;
            10'd525: cur_pix = 2'd1;
            10'd526: cur_pix = 2'd0;
            10'd527: cur_pix = 2'd0;
            10'd528: cur_pix = 2'd0;
            10'd529: cur_pix = 2'd0;
            10'd530: cur_pix = 2'd1;
            10'd531: cur_pix = 2'd3;
            10'd532: cur_pix = 2'd2;
            10'd533: cur_pix = 2'd2;
            10'd534: cur_pix = 2'd1;
            10'd535: cur_pix = 2'd0;
            10'd536: cur_pix = 2'd0;
            10'd537: cur_pix = 2'd0;
            10'd538: cur_pix = 2'd0;
            10'd539: cur_pix = 2'd3;
            10'd540: cur_pix = 2'd3;
            10'd541: cur_pix = 2'd2;
            10'd542: cur_pix = 2'd0;
            10'd543: cur_pix = 2'd0;
            10'd544: cur_pix = 2'd0;
            10'd545: cur_pix = 2'd0;
            10'd546: cur_pix = 2'd3;
            10'd547: cur_pix = 2'd2;
            10'd548: cur_pix = 2'd2;
            10'd549: cur_pix = 2'd0;
            10'd550: cur_pix = 2'd0;
            10'd551: cur_pix = 2'd0;
            10'd552: cur_pix = 2'd0;
            10'd553: cur_pix = 2'd1;
            10'd554: cur_pix = 2'd2;
            10'd555: cur_pix = 2'd1;
            10'd556: cur_pix = 2'd3;
            10'd557: cur_pix = 2'd0;
            10'd558: cur_pix = 2'd0;
            10'd559: cur_pix = 2'd0;
            10'd560: cur_pix = 2'd0;
            10'd561: cur_pix = 2'd0;
            10'd562: cur_pix = 2'd3;
            10'd563: cur_pix = 2'd1;
            10'd564: cur_pix = 2'd2;
            10'd565: cur_pix = 2'd1;
            10'd566: cur_pix = 2'd0;
            10'd567: cur_pix = 2'd0;
            10'd568: cur_pix = 2'd0;
            10'd569: cur_pix = 2'd0;
            10'd570: cur_pix = 2'd1;
            10'd571: cur_pix = 2'd3;
            10'd572: cur_pix = 2'd2;
            10'd573: cur_pix = 2'd0;
            10'd574: cur_pix = 2'd0;
            10'd575: cur_pix = 2'd0;
            10'd576: cur_pix = 2'd0;
            10'd577: cur_pix = 2'd0;
            10'd578: cur_pix = 2'd2;
            10'd579: cur_pix = 2'd3;
            10'd580: cur_pix = 2'd2;
            10'd581: cur_pix = 2'd0;
            10'd582: cur_pix = 2'd0;
            10'd583: cur_pix = 2'd0;
            10'd584: cur_pix = 2'd0;
            10'd585: cur_pix = 2'd0;
            10'd586: cur_pix = 2'd3;
            10'd587: cur_pix = 2'd2;
            10'd588: cur_pix = 2'd2;
            10'd589: cur_pix = 2'd3;
            10'd590: cur_pix = 2'd0;
            10'd591: cur_pix = 2'd0;
            10'd592: cur_pix = 2'd0;
            10'd593: cur_pix = 2'd1;
            10'd594: cur_pix = 2'd3;
            10'd595: cur_pix = 2'd0;
            10'd596: cur_pix = 2'd2;
            10'd597: cur_pix = 2'd3;
            10'd598: cur_pix = 2'd1;
            10'd599: cur_pix = 2'd0;
            10'd600: cur_pix = 2'd0;
            10'd601: cur_pix = 2'd0;
            10'd602: cur_pix = 2'd2;
            10'd603: cur_pix = 2'd3;
            10'd604: cur_pix = 2'd3;
            10'd605: cur_pix = 2'd2;
            10'd606: cur_pix = 2'd2;
            10'd607: cur_pix = 2'd0;
            10'd608: cur_pix = 2'd0;
            10'd609: cur_pix = 2'd0;
            10'd610: cur_pix = 2'd0;
            10'd611: cur_pix = 2'd1;
            10'd612: cur_pix = 2'd0;
            10'd613: cur_pix = 2'd2;
            10'd614: cur_pix = 2'd3;
            10'd615: cur_pix = 2'd0;
            10'd616: cur_pix = 2'd0;
            10'd617: cur_pix = 2'd0;
            10'd618: cur_pix = 2'd1;
            10'd619: cur_pix = 2'd1;
            10'd620: cur_pix = 2'd0;
            10'd621: cur_pix = 2'd2;
            10'd622: cur_pix = 2'd2;
            10'd623: cur_pix = 2'd0;
            10'd624: cur_pix = 2'd0;
            10'd625: cur_pix = 2'd0;
            10'd626: cur_pix = 2'd3;
            10'd627: cur_pix = 2'd2;
            10'd628: cur_pix = 2'd0;
            10'd629: cur_pix = 2'd2;
            10'd630: cur_pix = 2'd1;
            10'd631: cur_pix = 2'd0;
            10'd632: cur_pix = 2'd0;
            10'd633: cur_pix = 2'd0;
            10'd634: cur_pix = 2'd2;
            10'd635: cur_pix = 2'd3;
            10'd636: cur_pix = 2'd3;
            10'd637: cur_pix = 2'd3;
            10'd638: cur_pix = 2'd0;
            10'd639: cur_pix = 2'd0;
            10'd640: cur_pix = 2'd0;
            10'd641: cur_pix = 2'd0;
            10'd642: cur_pix = 2'd1;
            10'd643: cur_pix = 2'd3;
            10'd644: cur_pix = 2'd2;
            10'd645: cur_pix = 2'd0;
            10'd646: cur_pix = 2'd0;
            10'd647: cur_pix = 2'd0;
            10'd648: cur_pix = 2'd0;
            10'd649: cur_pix = 2'd0;
            10'd650: cur_pix = 2'd2;
            10'd651: cur_pix = 2'd3;
            10'd652: cur_pix = 2'd3;
            10'd653: cur_pix = 2'd0;
            10'd654: cur_pix = 2'd0;
            10'd655: cur_pix = 2'd0;
            10'd656: cur_pix = 2'd0;
            10'd657: cur_pix = 2'd0;
            10'd658: cur_pix = 2'd2;
            10'd659: cur_pix = 2'd3;
            10'd660: cur_pix = 2'd2;
            10'd661: cur_pix = 2'd0;
            10'd662: cur_pix = 2'd0;
            10'd663: cur_pix = 2'd0;
            10'd664: cur_pix = 2'd0;
            10'd665: cur_pix = 2'd0;
            10'd666: cur_pix = 2'd2;
            10'd667: cur_pix = 2'd3;
            10'd668: cur_pix = 2'd2;
            10'd669: cur_pix = 2'd0;
            10'd670: cur_pix = 2'd0;
            10'd671: cur_pix = 2'd0;
            10'd672: cur_pix = 2'd0;
            10'd673: cur_pix = 2'd0;
            10'd674: cur_pix = 2'd3;
            10'd675: cur_pix = 2'd3;
            10'd676: cur_pix = 2'd0;
            10'd677: cur_pix = 2'd0;
            10'd678: cur_pix = 2'd0;
            10'd679: cur_pix = 2'd0;
            10'd680: cur_pix = 2'd0;
            10'd681: cur_pix = 2'd0;
            10'd682: cur_pix = 2'd3;
            10'd683: cur_pix = 2'd3;
            10'd684: cur_pix = 2'd0;
            10'd685: cur_pix = 2'd0;
            10'd686: cur_pix = 2'd0;
            10'd687: cur_pix = 2'd0;
            10'd688: cur_pix = 2'd0;
            10'd689: cur_pix = 2'd0;
            10'd690: cur_pix = 2'd2;
            10'd691: cur_pix = 2'd3;
            10'd692: cur_pix = 2'd0;
            10'd693: cur_pix = 2'd0;
            10'd694: cur_pix = 2'd0;
            10'd695: cur_pix = 2'd0;
            10'd696: cur_pix = 2'd0;
            10'd697: cur_pix = 2'd0;
            10'd698: cur_pix = 2'd0;
            10'd699: cur_pix = 2'd2;
            10'd700: cur_pix = 2'd2;
            10'd701: cur_pix = 2'd0;
            10'd702: cur_pix = 2'd0;
            10'd703: cur_pix = 2'd0;
            10'd704: cur_pix = 2'd0;
            10'd705: cur_pix = 2'd0;
            10'd706: cur_pix = 2'd2;
            10'd707: cur_pix = 2'd3;
            10'd708: cur_pix = 2'd3;
            10'd709: cur_pix = 2'd0;
            10'd710: cur_pix = 2'd0;
            10'd711: cur_pix = 2'd0;
            10'd712: cur_pix = 2'd0;
            10'd713: cur_pix = 2'd2;
            10'd714: cur_pix = 2'd3;
            10'd715: cur_pix = 2'd3;
            10'd716: cur_pix = 2'd3;
            10'd717: cur_pix = 2'd1;
            10'd718: cur_pix = 2'd0;
            10'd719: cur_pix = 2'd0;
            10'd720: cur_pix = 2'd0;
            10'd721: cur_pix = 2'd0;
            10'd722: cur_pix = 2'd1;
            10'd723: cur_pix = 2'd0;
            10'd724: cur_pix = 2'd3;
            10'd725: cur_pix = 2'd1;
            10'd726: cur_pix = 2'd0;
            10'd727: cur_pix = 2'd0;
            10'd728: cur_pix = 2'd0;
            10'd729: cur_pix = 2'd0;
            10'd730: cur_pix = 2'd0;
            10'd731: cur_pix = 2'd2;
            10'd732: cur_pix = 2'd3;
            10'd733: cur_pix = 2'd0;
            10'd734: cur_pix = 2'd0;
            10'd735: cur_pix = 2'd0;
            10'd736: cur_pix = 2'd0;
            10'd737: cur_pix = 2'd0;
            10'd738: cur_pix = 2'd1;
            10'd739: cur_pix = 2'd3;
            10'd740: cur_pix = 2'd1;
            10'd741: cur_pix = 2'd0;
            10'd742: cur_pix = 2'd0;
            10'd743: cur_pix = 2'd0;
            10'd744: cur_pix = 2'd0;
            10'd745: cur_pix = 2'd0;
            10'd746: cur_pix = 2'd2;
            10'd747: cur_pix = 2'd2;
            10'd748: cur_pix = 2'd1;
            10'd749: cur_pix = 2'd2;
            10'd750: cur_pix = 2'd2;
            10'd751: cur_pix = 2'd0;
            10'd752: cur_pix = 2'd0;
            10'd753: cur_pix = 2'd0;
            10'd754: cur_pix = 2'd3;
            10'd755: cur_pix = 2'd3;
            10'd756: cur_pix = 2'd3;
            10'd757: cur_pix = 2'd3;
            10'd758: cur_pix = 2'd1;
            10'd759: cur_pix = 2'd0;
            10'd760: cur_pix = 2'd0;
            10'd761: cur_pix = 2'd0;
            10'd762: cur_pix = 2'd3;
            10'd763: cur_pix = 2'd3;
            10'd764: cur_pix = 2'd2;
            10'd765: cur_pix = 2'd1;
            10'd766: cur_pix = 2'd0;
            10'd767: cur_pix = 2'd0;
            10'd768: cur_pix = 2'd0;
            10'd769: cur_pix = 2'd0;
            10'd770: cur_pix = 2'd3;
            10'd771: cur_pix = 2'd2;
            10'd772: cur_pix = 2'd0;
            10'd773: cur_pix = 2'd0;
            10'd774: cur_pix = 2'd0;
            10'd775: cur_pix = 2'd0;
            10'd776: cur_pix = 2'd0;
            10'd777: cur_pix = 2'd1;
            10'd778: cur_pix = 2'd3;
            10'd779: cur_pix = 2'd2;
            10'd780: cur_pix = 2'd3;
            10'd781: cur_pix = 2'd0;
            10'd782: cur_pix = 2'd0;
            10'd783: cur_pix = 2'd0;
            10'd784: cur_pix = 2'd0;
            10'd785: cur_pix = 2'd2;
            10'd786: cur_pix = 2'd2;
            10'd787: cur_pix = 2'd1;
            10'd788: cur_pix = 2'd3;
            10'd789: cur_pix = 2'd1;
            10'd790: cur_pix = 2'd0;
            10'd791: cur_pix = 2'd0;
            10'd792: cur_pix = 2'd0;
            10'd793: cur_pix = 2'd0;
            10'd794: cur_pix = 2'd0;
            10'd795: cur_pix = 2'd1;
            10'd796: cur_pix = 2'd3;
            10'd797: cur_pix = 2'd0;
            10'd798: cur_pix = 2'd0;
            10'd799: cur_pix = 2'd0;
            10'd800: cur_pix = 2'd0;
            10'd801: cur_pix = 2'd0;
            10'd802: cur_pix = 2'd0;
            10'd803: cur_pix = 2'd2;
            10'd804: cur_pix = 2'd2;
            10'd805: cur_pix = 2'd0;
            10'd806: cur_pix = 2'd0;
            10'd807: cur_pix = 2'd0;
            10'd808: cur_pix = 2'd0;
            10'd809: cur_pix = 2'd0;
            10'd810: cur_pix = 2'd1;
            10'd811: cur_pix = 2'd3;
            10'd812: cur_pix = 2'd2;
            10'd813: cur_pix = 2'd2;
            10'd814: cur_pix = 2'd0;
            10'd815: cur_pix = 2'd0;
            10'd816: cur_pix = 2'd0;
            10'd817: cur_pix = 2'd0;
            10'd818: cur_pix = 2'd2;
            10'd819: cur_pix = 2'd3;
            10'd820: cur_pix = 2'd3;
            10'd821: cur_pix = 2'd3;
            10'd822: cur_pix = 2'd2;
            10'd823: cur_pix = 2'd0;
            10'd824: cur_pix = 2'd0;
            10'd825: cur_pix = 2'd0;
            10'd826: cur_pix = 2'd3;
            10'd827: cur_pix = 2'd2;
            10'd828: cur_pix = 2'd1;
            10'd829: cur_pix = 2'd1;
            10'd830: cur_pix = 2'd0;
            10'd831: cur_pix = 2'd0;
            10'd832: cur_pix = 2'd0;
            10'd833: cur_pix = 2'd0;
            10'd834: cur_pix = 2'd0;
            10'd835: cur_pix = 2'd1;
            10'd836: cur_pix = 2'd2;
            10'd837: cur_pix = 2'd1;
            10'd838: cur_pix = 2'd0;
            10'd839: cur_pix = 2'd0;
            10'd840: cur_pix = 2'd0;
            10'd841: cur_pix = 2'd0;
            10'd842: cur_pix = 2'd0;
            10'd843: cur_pix = 2'd3;
            10'd844: cur_pix = 2'd2;
            10'd845: cur_pix = 2'd0;
            10'd846: cur_pix = 2'd0;
            10'd847: cur_pix = 2'd0;
            10'd848: cur_pix = 2'd0;
            10'd849: cur_pix = 2'd0;
            10'd850: cur_pix = 2'd1;
            10'd851: cur_pix = 2'd3;
            10'd852: cur_pix = 2'd0;
            10'd853: cur_pix = 2'd0;
            10'd854: cur_pix = 2'd0;
            10'd855: cur_pix = 2'd0;
            10'd856: cur_pix = 2'd0;
            10'd857: cur_pix = 2'd0;
            10'd858: cur_pix = 2'd2;
            10'd859: cur_pix = 2'd2;
            10'd860: cur_pix = 2'd0;
            10'd861: cur_pix = 2'd0;
            10'd862: cur_pix = 2'd0;
            10'd863: cur_pix = 2'd0;
            10'd864: cur_pix = 2'd0;
            10'd865: cur_pix = 2'd0;
            10'd866: cur_pix = 2'd2;
            10'd867: cur_pix = 2'd3;
            10'd868: cur_pix = 2'd3;
            10'd869: cur_pix = 2'd2;
            10'd870: cur_pix = 2'd1;
            10'd871: cur_pix = 2'd0;
            10'd872: cur_pix = 2'd0;
            10'd873: cur_pix = 2'd0;
            10'd874: cur_pix = 2'd2;
            10'd875: cur_pix = 2'd3;
            10'd876: cur_pix = 2'd1;
            10'd877: cur_pix = 2'd2;
            10'd878: cur_pix = 2'd3;
            10'd879: cur_pix = 2'd0;
            10'd880: cur_pix = 2'd0;
            10'd881: cur_pix = 2'd0;
            10'd882: cur_pix = 2'd1;
            10'd883: cur_pix = 2'd3;
            10'd884: cur_pix = 2'd1;
            10'd885: cur_pix = 2'd2;
            10'd886: cur_pix = 2'd3;
            10'd887: cur_pix = 2'd0;
            10'd888: cur_pix = 2'd0;
            10'd889: cur_pix = 2'd0;
            10'd890: cur_pix = 2'd0;
            10'd891: cur_pix = 2'd1;
            10'd892: cur_pix = 2'd3;
            10'd893: cur_pix = 2'd3;
            10'd894: cur_pix = 2'd2;
            10'd895: cur_pix = 2'd0;
            10'd896: cur_pix = 2'd0;
            10'd897: cur_pix = 2'd0;
            10'd898: cur_pix = 2'd2;
            10'd899: cur_pix = 2'd3;
            10'd900: cur_pix = 2'd3;
            10'd901: cur_pix = 2'd3;
            10'd902: cur_pix = 2'd3;
            10'd903: cur_pix = 2'd0;
            10'd904: cur_pix = 2'd0;
            10'd905: cur_pix = 2'd2;
            10'd906: cur_pix = 2'd3;
            10'd907: cur_pix = 2'd2;
            10'd908: cur_pix = 2'd2;
            10'd909: cur_pix = 2'd1;
            10'd910: cur_pix = 2'd0;
            10'd911: cur_pix = 2'd0;
            10'd912: cur_pix = 2'd0;
            10'd913: cur_pix = 2'd1;
            10'd914: cur_pix = 2'd3;
            10'd915: cur_pix = 2'd2;
            10'd916: cur_pix = 2'd0;
            10'd917: cur_pix = 2'd0;
            10'd918: cur_pix = 2'd0;
            10'd919: cur_pix = 2'd0;
            10'd920: cur_pix = 2'd0;
            10'd921: cur_pix = 2'd0;
            10'd922: cur_pix = 2'd2;
            10'd923: cur_pix = 2'd3;
            10'd924: cur_pix = 2'd2;
            10'd925: cur_pix = 2'd0;
            10'd926: cur_pix = 2'd0;
            10'd927: cur_pix = 2'd0;
            10'd928: cur_pix = 2'd0;
            10'd929: cur_pix = 2'd0;
            10'd930: cur_pix = 2'd0;
            10'd931: cur_pix = 2'd2;
            10'd932: cur_pix = 2'd3;
            10'd933: cur_pix = 2'd0;
            10'd934: cur_pix = 2'd0;
            10'd935: cur_pix = 2'd0;
            10'd936: cur_pix = 2'd0;
            10'd937: cur_pix = 2'd0;
            10'd938: cur_pix = 2'd0;
            10'd939: cur_pix = 2'd2;
            10'd940: cur_pix = 2'd3;
            10'd941: cur_pix = 2'd0;
            10'd942: cur_pix = 2'd0;
            10'd943: cur_pix = 2'd0;
            10'd944: cur_pix = 2'd0;
            10'd945: cur_pix = 2'd0;
            10'd946: cur_pix = 2'd1;
            10'd947: cur_pix = 2'd2;
            10'd948: cur_pix = 2'd2;
            10'd949: cur_pix = 2'd0;
            10'd950: cur_pix = 2'd0;
            10'd951: cur_pix = 2'd0;
            10'd952: cur_pix = 2'd0;
            10'd953: cur_pix = 2'd0;
            10'd954: cur_pix = 2'd3;
            10'd955: cur_pix = 2'd3;
            10'd956: cur_pix = 2'd1;
            10'd957: cur_pix = 2'd0;
            10'd958: cur_pix = 2'd0;
            10'd959: cur_pix = 2'd0;
            10'd960: cur_pix = 2'd0;
            10'd961: cur_pix = 2'd0;
            10'd962: cur_pix = 2'd2;
            10'd963: cur_pix = 2'd3;
            10'd964: cur_pix = 2'd3;
            10'd965: cur_pix = 2'd3;
            10'd966: cur_pix = 2'd0;
            10'd967: cur_pix = 2'd0;
            10'd968: cur_pix = 2'd0;
            10'd969: cur_pix = 2'd0;
            10'd970: cur_pix = 2'd3;
            10'd971: cur_pix = 2'd2;
            10'd972: cur_pix = 2'd2;
            10'd973: cur_pix = 2'd2;
            10'd974: cur_pix = 2'd0;
            10'd975: cur_pix = 2'd0;
            10'd976: cur_pix = 2'd0;
            10'd977: cur_pix = 2'd0;
            10'd978: cur_pix = 2'd3;
            10'd979: cur_pix = 2'd1;
            10'd980: cur_pix = 2'd0;
            10'd981: cur_pix = 2'd0;
            10'd982: cur_pix = 2'd0;
            10'd983: cur_pix = 2'd0;
            10'd984: cur_pix = 2'd0;
            10'd985: cur_pix = 2'd1;
            10'd986: cur_pix = 2'd3;
            10'd987: cur_pix = 2'd2;
            10'd988: cur_pix = 2'd3;
            10'd989: cur_pix = 2'd2;
            10'd990: cur_pix = 2'd0;
            10'd991: cur_pix = 2'd0;
            10'd992: cur_pix = 2'd0;
            10'd993: cur_pix = 2'd1;
            10'd994: cur_pix = 2'd3;
            10'd995: cur_pix = 2'd3;
            10'd996: cur_pix = 2'd2;
            10'd997: cur_pix = 2'd3;
            10'd998: cur_pix = 2'd1;
            10'd999: cur_pix = 2'd0;
            10'd1000: cur_pix = 2'd0;
            10'd1001: cur_pix = 2'd0;
            10'd1002: cur_pix = 2'd1;
            10'd1003: cur_pix = 2'd0;
            10'd1004: cur_pix = 2'd0;
            10'd1005: cur_pix = 2'd3;
            10'd1006: cur_pix = 2'd1;
            10'd1007: cur_pix = 2'd0;
            10'd1008: cur_pix = 2'd0;
            10'd1009: cur_pix = 2'd0;
            10'd1010: cur_pix = 2'd0;
            10'd1011: cur_pix = 2'd1;
            10'd1012: cur_pix = 2'd3;
            10'd1013: cur_pix = 2'd2;
            10'd1014: cur_pix = 2'd0;
            10'd1015: cur_pix = 2'd0;
            10'd1016: cur_pix = 2'd0;
            10'd1017: cur_pix = 2'd0;
            10'd1018: cur_pix = 2'd2;
            10'd1019: cur_pix = 2'd3;
            10'd1020: cur_pix = 2'd2;
            10'd1021: cur_pix = 2'd0;
            10'd1022: cur_pix = 2'd0;
            10'd1023: cur_pix = 2'd0;
            default: cur_pix = 2'd0;
        endcase
    end

    // Layer 1 weight ROM: 15 signed INT2 weights per input index
    reg signed [1:0] w1_0;
    reg signed [1:0] w1_1;
    reg signed [1:0] w1_2;
    reg signed [1:0] w1_3;
    reg signed [1:0] w1_4;
    reg signed [1:0] w1_5;
    reg signed [1:0] w1_6;
    reg signed [1:0] w1_7;
    reg signed [1:0] w1_8;
    reg signed [1:0] w1_9;
    reg signed [1:0] w1_10;
    reg signed [1:0] w1_11;
    reg signed [1:0] w1_12;
    reg signed [1:0] w1_13;
    reg signed [1:0] w1_14;
    always @(*) begin
        case (step[5:0])
            6'd0: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd1: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd2: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd3: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd4: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd5: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=-2'sd1; w1_3=-2'sd1; w1_4=-2'sd1; w1_5=2'sd0; w1_6=-2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=-2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd6: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=-2'sd1; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd1; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd7: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd8: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd9: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd10: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=-2'sd1; w1_3=2'sd0; w1_4=-2'sd1; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=2'sd0; w1_12=2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd11: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd12: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd1; w1_11=2'sd0; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd13: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=-2'sd1; w1_3=2'sd0; w1_4=-2'sd1; w1_5=2'sd0; w1_6=2'sd1; w1_7=2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd14: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd15: begin w1_0=2'sd0; w1_1=2'sd1; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd16: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd1; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd17: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd18: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=-2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=-2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd19: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=-2'sd1; w1_9=-2'sd1; w1_10=2'sd0; w1_11=-2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd20: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd0; w1_3=2'sd0; w1_4=-2'sd1; w1_5=2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd1; w1_10=2'sd1; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd21: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd0; w1_3=2'sd1; w1_4=-2'sd1; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd22: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd23: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd24: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd25: begin w1_0=2'sd1; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=-2'sd1; w1_8=2'sd0; w1_9=-2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd26: begin w1_0=-2'sd1; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=-2'sd1; w1_10=-2'sd1; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd27: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd2; w1_4=-2'sd1; w1_5=2'sd0; w1_6=-2'sd1; w1_7=-2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=-2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd28: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=-2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd29: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd1; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd30: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd1; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd31: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd1; end
            6'd32: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd33: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd1; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=-2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd34: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd1; w1_3=2'sd0; w1_4=2'sd1; w1_5=2'sd0; w1_6=2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd35: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=-2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=-2'sd1; w1_14=2'sd0; end
            6'd36: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=-2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd37: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd1; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd1; w1_10=2'sd0; w1_11=2'sd1; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd38: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd1; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=2'sd0; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd39: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd40: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd41: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd1; w1_3=2'sd0; w1_4=2'sd1; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=-2'sd1; end
            6'd42: begin w1_0=2'sd0; w1_1=2'sd1; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd1; w1_5=2'sd0; w1_6=2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=-2'sd1; w1_10=-2'sd1; w1_11=2'sd0; w1_12=2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd43: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd1; w1_6=2'sd0; w1_7=2'sd1; w1_8=2'sd0; w1_9=-2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd44: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd1; w1_3=-2'sd1; w1_4=2'sd1; w1_5=2'sd1; w1_6=-2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=-2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd45: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=-2'sd1; w1_11=2'sd0; w1_12=2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd46: begin w1_0=2'sd0; w1_1=2'sd1; w1_2=2'sd0; w1_3=-2'sd1; w1_4=2'sd0; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd1; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd47: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd48: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd49: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd50: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=-2'sd1; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd51: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd52: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd0; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd1; w1_11=-2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd53: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=-2'sd1; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=-2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd1; w1_11=-2'sd1; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd54: begin w1_0=2'sd0; w1_1=2'sd1; w1_2=-2'sd1; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd55: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=-2'sd1; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd56: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd1; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd57: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd58: begin w1_0=2'sd0; w1_1=-2'sd1; w1_2=2'sd0; w1_3=2'sd0; w1_4=-2'sd1; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=-2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd59: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=-2'sd1; w1_5=-2'sd1; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd60: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=-2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=-2'sd1; w1_12=2'sd1; w1_13=2'sd0; w1_14=2'sd0; end
            6'd61: begin w1_0=2'sd0; w1_1=2'sd1; w1_2=-2'sd1; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=-2'sd1; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd1; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd62: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd1; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            6'd63: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=-2'sd1; w1_3=2'sd0; w1_4=-2'sd1; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd1; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
            default: begin w1_0=2'sd0; w1_1=2'sd0; w1_2=2'sd0; w1_3=2'sd0; w1_4=2'sd0; w1_5=2'sd0; w1_6=2'sd0; w1_7=2'sd0; w1_8=2'sd0; w1_9=2'sd0; w1_10=2'sd0; w1_11=2'sd0; w1_12=2'sd0; w1_13=2'sd0; w1_14=2'sd0; end
        endcase
    end

    // Layer 1 MACs (unmodified, pragma-free -> packed 3x per DSP48E1 by xilinx_dsp_pack.so!)
    wire l1_rst = rst || (state == S_IDLE);
    wire l1_en  = (state == S_L1);
    reg  signed [9:0] acc1_0;
    wire signed [4:0] p1_0 = $signed({1'b0, cur_pix}) * w1_0;
    reg  signed [9:0] acc1_1;
    wire signed [4:0] p1_1 = $signed({1'b0, cur_pix}) * w1_1;
    reg  signed [9:0] acc1_2;
    wire signed [4:0] p1_2 = $signed({1'b0, cur_pix}) * w1_2;
    reg  signed [9:0] acc1_3;
    wire signed [4:0] p1_3 = $signed({1'b0, cur_pix}) * w1_3;
    reg  signed [9:0] acc1_4;
    wire signed [4:0] p1_4 = $signed({1'b0, cur_pix}) * w1_4;
    reg  signed [9:0] acc1_5;
    wire signed [4:0] p1_5 = $signed({1'b0, cur_pix}) * w1_5;
    reg  signed [9:0] acc1_6;
    wire signed [4:0] p1_6 = $signed({1'b0, cur_pix}) * w1_6;
    reg  signed [9:0] acc1_7;
    wire signed [4:0] p1_7 = $signed({1'b0, cur_pix}) * w1_7;
    reg  signed [9:0] acc1_8;
    wire signed [4:0] p1_8 = $signed({1'b0, cur_pix}) * w1_8;
    reg  signed [9:0] acc1_9;
    wire signed [4:0] p1_9 = $signed({1'b0, cur_pix}) * w1_9;
    reg  signed [9:0] acc1_10;
    wire signed [4:0] p1_10 = $signed({1'b0, cur_pix}) * w1_10;
    reg  signed [9:0] acc1_11;
    wire signed [4:0] p1_11 = $signed({1'b0, cur_pix}) * w1_11;
    reg  signed [9:0] acc1_12;
    wire signed [4:0] p1_12 = $signed({1'b0, cur_pix}) * w1_12;
    reg  signed [9:0] acc1_13;
    wire signed [4:0] p1_13 = $signed({1'b0, cur_pix}) * w1_13;
    reg  signed [9:0] acc1_14;
    wire signed [4:0] p1_14 = $signed({1'b0, cur_pix}) * w1_14;
    always @(posedge clk) begin
        if (l1_rst) begin
            acc1_0 <= 10'sd0; acc1_1 <= 10'sd0; acc1_2 <= 10'sd0; acc1_3 <= 10'sd0; acc1_4 <= 10'sd0; acc1_5 <= 10'sd0; acc1_6 <= 10'sd0; acc1_7 <= 10'sd0; acc1_8 <= 10'sd0; acc1_9 <= 10'sd0; acc1_10 <= 10'sd0; acc1_11 <= 10'sd0; acc1_12 <= 10'sd0; acc1_13 <= 10'sd0; acc1_14 <= 10'sd0;
        end else if (l1_en) begin
            acc1_0 <= acc1_0 + p1_0; acc1_1 <= acc1_1 + p1_1; acc1_2 <= acc1_2 + p1_2; acc1_3 <= acc1_3 + p1_3; acc1_4 <= acc1_4 + p1_4; acc1_5 <= acc1_5 + p1_5; acc1_6 <= acc1_6 + p1_6; acc1_7 <= acc1_7 + p1_7; acc1_8 <= acc1_8 + p1_8; acc1_9 <= acc1_9 + p1_9; acc1_10 <= acc1_10 + p1_10; acc1_11 <= acc1_11 + p1_11; acc1_12 <= acc1_12 + p1_12; acc1_13 <= acc1_13 + p1_13; acc1_14 <= acc1_14 + p1_14;
        end
    end

    // Hidden activation registers (ReLU + rshift + clip UINT2 [0..3])
    reg [1:0] h_reg_0;
    reg [1:0] h_reg_1;
    reg [1:0] h_reg_2;
    reg [1:0] h_reg_3;
    reg [1:0] h_reg_4;
    reg [1:0] h_reg_5;
    reg [1:0] h_reg_6;
    reg [1:0] h_reg_7;
    reg [1:0] h_reg_8;
    reg [1:0] h_reg_9;
    reg [1:0] h_reg_10;
    reg [1:0] h_reg_11;
    reg [1:0] h_reg_12;
    reg [1:0] h_reg_13;
    reg [1:0] h_reg_14;
    reg [1:0] cur_h;
    always @(*) begin
        case (step[3:0])
            4'd0: cur_h = h_reg_0;
            4'd1: cur_h = h_reg_1;
            4'd2: cur_h = h_reg_2;
            4'd3: cur_h = h_reg_3;
            4'd4: cur_h = h_reg_4;
            4'd5: cur_h = h_reg_5;
            4'd6: cur_h = h_reg_6;
            4'd7: cur_h = h_reg_7;
            4'd8: cur_h = h_reg_8;
            4'd9: cur_h = h_reg_9;
            4'd10: cur_h = h_reg_10;
            4'd11: cur_h = h_reg_11;
            4'd12: cur_h = h_reg_12;
            4'd13: cur_h = h_reg_13;
            4'd14: cur_h = h_reg_14;
            default: cur_h = 2'd0;
        endcase
    end

    // Layer 2 weight ROM: 10 signed INT2 weights per hidden index
    reg signed [1:0] w2_0;
    reg signed [1:0] w2_1;
    reg signed [1:0] w2_2;
    reg signed [1:0] w2_3;
    reg signed [1:0] w2_4;
    reg signed [1:0] w2_5;
    reg signed [1:0] w2_6;
    reg signed [1:0] w2_7;
    reg signed [1:0] w2_8;
    reg signed [1:0] w2_9;
    always @(*) begin
        case (step[3:0])
            4'd0: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd1: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd1; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd2: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd1; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd3: begin w2_0=2'sd1; w2_1=2'sd0; w2_2=2'sd1; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd4: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd1; w2_5=2'sd0; w2_6=2'sd1; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd5: begin w2_0=2'sd0; w2_1=2'sd1; w2_2=2'sd0; w2_3=-2'sd1; w2_4=2'sd1; w2_5=-2'sd1; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd6: begin w2_0=2'sd1; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd7: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd1; w2_8=2'sd0; w2_9=2'sd0; end
            4'd8: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd9: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd1; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd1; end
            4'd10: begin w2_0=2'sd0; w2_1=2'sd1; w2_2=2'sd1; w2_3=2'sd1; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd11: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd1; w2_8=2'sd0; w2_9=2'sd0; end
            4'd12: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=-2'sd1; w2_8=2'sd1; w2_9=2'sd0; end
            4'd13: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            4'd14: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
            default: begin w2_0=2'sd0; w2_1=2'sd0; w2_2=2'sd0; w2_3=2'sd0; w2_4=2'sd0; w2_5=2'sd0; w2_6=2'sd0; w2_7=2'sd0; w2_8=2'sd0; w2_9=2'sd0; end
        endcase
    end

    // Layer 2 MACs (unmodified, pragma-free -> packed 3x per DSP48E1 by xilinx_dsp_pack.so!)
    wire l2_rst = rst || (state == S_IDLE);
    wire l2_en  = (state == S_L2);
    reg  signed [9:0] acc2_0;
    wire signed [4:0] p2_0 = $signed({1'b0, cur_h}) * w2_0;
    reg  signed [9:0] acc2_1;
    wire signed [4:0] p2_1 = $signed({1'b0, cur_h}) * w2_1;
    reg  signed [9:0] acc2_2;
    wire signed [4:0] p2_2 = $signed({1'b0, cur_h}) * w2_2;
    reg  signed [9:0] acc2_3;
    wire signed [4:0] p2_3 = $signed({1'b0, cur_h}) * w2_3;
    reg  signed [9:0] acc2_4;
    wire signed [4:0] p2_4 = $signed({1'b0, cur_h}) * w2_4;
    reg  signed [9:0] acc2_5;
    wire signed [4:0] p2_5 = $signed({1'b0, cur_h}) * w2_5;
    reg  signed [9:0] acc2_6;
    wire signed [4:0] p2_6 = $signed({1'b0, cur_h}) * w2_6;
    reg  signed [9:0] acc2_7;
    wire signed [4:0] p2_7 = $signed({1'b0, cur_h}) * w2_7;
    reg  signed [9:0] acc2_8;
    wire signed [4:0] p2_8 = $signed({1'b0, cur_h}) * w2_8;
    reg  signed [9:0] acc2_9;
    wire signed [4:0] p2_9 = $signed({1'b0, cur_h}) * w2_9;
    always @(posedge clk) begin
        if (l2_rst) begin
            acc2_0 <= 10'sd0; acc2_1 <= 10'sd0; acc2_2 <= 10'sd0; acc2_3 <= 10'sd0; acc2_4 <= 10'sd0; acc2_5 <= 10'sd0; acc2_6 <= 10'sd0; acc2_7 <= 10'sd0; acc2_8 <= 10'sd0; acc2_9 <= 10'sd0;
        end else if (l2_en) begin
            acc2_0 <= acc2_0 + p2_0; acc2_1 <= acc2_1 + p2_1; acc2_2 <= acc2_2 + p2_2; acc2_3 <= acc2_3 + p2_3; acc2_4 <= acc2_4 + p2_4; acc2_5 <= acc2_5 + p2_5; acc2_6 <= acc2_6 + p2_6; acc2_7 <= acc2_7 + p2_7; acc2_8 <= acc2_8 + p2_8; acc2_9 <= acc2_9 + p2_9;
        end
    end

    // Post-accumulation biases & exact ArgMax
    wire signed [10:0] logit_0 = acc2_0 + -10'sd1;
    wire signed [10:0] logit_1 = acc2_1 + -10'sd1;
    wire signed [10:0] logit_2 = acc2_2 + -10'sd1;
    wire signed [10:0] logit_3 = acc2_3 + 10'sd0;
    wire signed [10:0] logit_4 = acc2_4 + -10'sd1;
    wire signed [10:0] logit_5 = acc2_5 + 10'sd2;
    wire signed [10:0] logit_6 = acc2_6 + 10'sd0;
    wire signed [10:0] logit_7 = acc2_7 + 10'sd0;
    wire signed [10:0] logit_8 = acc2_8 + 10'sd0;
    wire signed [10:0] logit_9 = acc2_9 + 10'sd1;
    reg [3:0] best_c;
    reg signed [10:0] best_v;
    always @(*) begin
        best_c = 4'd0; best_v = logit_0;
        if (logit_1 > best_v) begin best_v = logit_1; best_c = 4'd1; end
        if (logit_2 > best_v) begin best_v = logit_2; best_c = 4'd2; end
        if (logit_3 > best_v) begin best_v = logit_3; best_c = 4'd3; end
        if (logit_4 > best_v) begin best_v = logit_4; best_c = 4'd4; end
        if (logit_5 > best_v) begin best_v = logit_5; best_c = 4'd5; end
        if (logit_6 > best_v) begin best_v = logit_6; best_c = 4'd6; end
        if (logit_7 > best_v) begin best_v = logit_7; best_c = 4'd7; end
        if (logit_8 > best_v) begin best_v = logit_8; best_c = 4'd8; end
        if (logit_9 > best_v) begin best_v = logit_9; best_c = 4'd9; end
    end

    // Fold all 10 logits into a 16-bit exact verification signature
    wire [15:0] sig_comb =
        ({5'd0, logit_0[10:0]} ^ ({11'd0, logit_0[4:0]} << 0)) ^
        ({5'd0, logit_1[10:0]} ^ ({11'd0, logit_1[4:0]} << 1)) ^
        ({5'd0, logit_2[10:0]} ^ ({11'd0, logit_2[4:0]} << 2)) ^
        ({5'd0, logit_3[10:0]} ^ ({11'd0, logit_3[4:0]} << 3)) ^
        ({5'd0, logit_4[10:0]} ^ ({11'd0, logit_4[4:0]} << 4)) ^
        ({5'd0, logit_5[10:0]} ^ ({11'd0, logit_5[4:0]} << 5)) ^
        ({5'd0, logit_6[10:0]} ^ ({11'd0, logit_6[4:0]} << 0)) ^
        ({5'd0, logit_7[10:0]} ^ ({11'd0, logit_7[4:0]} << 1)) ^
        ({5'd0, logit_8[10:0]} ^ ({11'd0, logit_8[4:0]} << 2)) ^
        ({5'd0, logit_9[10:0]} ^ ({11'd0, logit_9[4:0]} << 3));

    // Control FSM
    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE; step <= 7'd0; done <= 1'b0;
            pred_class <= 4'd0; logit_sig <= 16'd0;
            h_reg_0 <= 2'd0; h_reg_1 <= 2'd0; h_reg_2 <= 2'd0; h_reg_3 <= 2'd0; h_reg_4 <= 2'd0; h_reg_5 <= 2'd0; h_reg_6 <= 2'd0; h_reg_7 <= 2'd0; h_reg_8 <= 2'd0; h_reg_9 <= 2'd0; h_reg_10 <= 2'd0; h_reg_11 <= 2'd0; h_reg_12 <= 2'd0; h_reg_13 <= 2'd0; h_reg_14 <= 2'd0;
        end else begin
            case (state)
                S_IDLE: begin
                    done <= 1'b0; step <= 7'd0;
                    if (start) state <= S_L1;
                end
                S_L1: begin
                    if (step == 7'd63) begin
                        step <= 7'd0; state <= S_ACT;
                    end else step <= step + 7'd1;
                end
                S_ACT: begin
                    if (acc1_0 + 10'sd0 <= 0) h_reg_0 <= 2'd0;
                    else if ((acc1_0 + 10'sd0) >= 3) h_reg_0 <= 2'd3;
                    else h_reg_0 <= (acc1_0 + 10'sd0) & 2'd3;
                    if (acc1_1 + -10'sd1 <= 0) h_reg_1 <= 2'd0;
                    else if ((acc1_1 + -10'sd1) >= 3) h_reg_1 <= 2'd3;
                    else h_reg_1 <= (acc1_1 + -10'sd1) & 2'd3;
                    if (acc1_2 + 10'sd0 <= 0) h_reg_2 <= 2'd0;
                    else if ((acc1_2 + 10'sd0) >= 3) h_reg_2 <= 2'd3;
                    else h_reg_2 <= (acc1_2 + 10'sd0) & 2'd3;
                    if (acc1_3 + 10'sd0 <= 0) h_reg_3 <= 2'd0;
                    else if ((acc1_3 + 10'sd0) >= 3) h_reg_3 <= 2'd3;
                    else h_reg_3 <= (acc1_3 + 10'sd0) & 2'd3;
                    if (acc1_4 + 10'sd0 <= 0) h_reg_4 <= 2'd0;
                    else if ((acc1_4 + 10'sd0) >= 3) h_reg_4 <= 2'd3;
                    else h_reg_4 <= (acc1_4 + 10'sd0) & 2'd3;
                    if (acc1_5 + 10'sd0 <= 0) h_reg_5 <= 2'd0;
                    else if ((acc1_5 + 10'sd0) >= 3) h_reg_5 <= 2'd3;
                    else h_reg_5 <= (acc1_5 + 10'sd0) & 2'd3;
                    if (acc1_6 + 10'sd0 <= 0) h_reg_6 <= 2'd0;
                    else if ((acc1_6 + 10'sd0) >= 3) h_reg_6 <= 2'd3;
                    else h_reg_6 <= (acc1_6 + 10'sd0) & 2'd3;
                    if (acc1_7 + 10'sd0 <= 0) h_reg_7 <= 2'd0;
                    else if ((acc1_7 + 10'sd0) >= 3) h_reg_7 <= 2'd3;
                    else h_reg_7 <= (acc1_7 + 10'sd0) & 2'd3;
                    if (acc1_8 + 10'sd0 <= 0) h_reg_8 <= 2'd0;
                    else if ((acc1_8 + 10'sd0) >= 3) h_reg_8 <= 2'd3;
                    else h_reg_8 <= (acc1_8 + 10'sd0) & 2'd3;
                    if (acc1_9 + 10'sd0 <= 0) h_reg_9 <= 2'd0;
                    else if ((acc1_9 + 10'sd0) >= 3) h_reg_9 <= 2'd3;
                    else h_reg_9 <= (acc1_9 + 10'sd0) & 2'd3;
                    if (acc1_10 + 10'sd0 <= 0) h_reg_10 <= 2'd0;
                    else if ((acc1_10 + 10'sd0) >= 3) h_reg_10 <= 2'd3;
                    else h_reg_10 <= (acc1_10 + 10'sd0) & 2'd3;
                    if (acc1_11 + 10'sd0 <= 0) h_reg_11 <= 2'd0;
                    else if ((acc1_11 + 10'sd0) >= 3) h_reg_11 <= 2'd3;
                    else h_reg_11 <= (acc1_11 + 10'sd0) & 2'd3;
                    if (acc1_12 + -10'sd1 <= 0) h_reg_12 <= 2'd0;
                    else if ((acc1_12 + -10'sd1) >= 3) h_reg_12 <= 2'd3;
                    else h_reg_12 <= (acc1_12 + -10'sd1) & 2'd3;
                    if (acc1_13 + 10'sd0 <= 0) h_reg_13 <= 2'd0;
                    else if ((acc1_13 + 10'sd0) >= 3) h_reg_13 <= 2'd3;
                    else h_reg_13 <= (acc1_13 + 10'sd0) & 2'd3;
                    if (acc1_14 + 10'sd0 <= 0) h_reg_14 <= 2'd0;
                    else if ((acc1_14 + 10'sd0) >= 3) h_reg_14 <= 2'd3;
                    else h_reg_14 <= (acc1_14 + 10'sd0) & 2'd3;
                    step <= 7'd0; state <= S_L2;
                end
                S_L2: begin
                    if (step == 7'd14) begin
                        step <= 7'd0; state <= S_ARG;
                    end else step <= step + 7'd1;
                end
                S_ARG: begin
                    pred_class <= best_c;
                    logit_sig  <= sig_comb;
                    done       <= 1'b1;
                    state      <= S_DONE;
                end
                S_DONE: begin
                    if (!start) state <= S_IDLE;
                end
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
