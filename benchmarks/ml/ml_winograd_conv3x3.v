`default_nettype none
// Exact integer Winograd F(2x2, 3x3) Conv2D (2x2 output tile from 4x4 input tile,
// 3x3 kernel) — ZERO division, exact 4x-scaled integer match to direct Conv2D!
//   G = [[2,0,0],[1,1,1],[1,-1,1],[0,0,2]]
//   B^T = [[1,0,-1,0],[0,1,1,0],[0,-1,1,0],[0,1,0,-1]]
//   A^T = [[1,1,1,0],[0,1,-1,-1]]
//   Direct Conv2D:   36 multiplies (4 outputs x 9 taps)
//   Winograd F(2x2): 16 multiplies (-55.6% DSP48E1!!)

module conv2d_direct_4x4 (
    input  wire signed [7:0] d00,d01,d02,d03, d10,d11,d12,d13, d20,d21,d22,d23, d30,d31,d32,d33,
    input  wire signed [7:0] g00,g01,g02, g10,g11,g12, g20,g21,g22,
    output wire signed [21:0] y00, y01, y10, y11
);
    assign y00 = d00*g00 + d01*g01 + d02*g02 + d10*g10 + d11*g11 + d12*g12 + d20*g20 + d21*g21 + d22*g22;
    assign y01 = d01*g00 + d02*g01 + d03*g02 + d11*g10 + d12*g11 + d13*g12 + d21*g20 + d22*g21 + d23*g22;
    assign y10 = d10*g00 + d11*g01 + d12*g02 + d20*g10 + d21*g11 + d22*g12 + d30*g20 + d31*g21 + d32*g22;
    assign y11 = d11*g00 + d12*g01 + d13*g02 + d21*g10 + d22*g11 + d23*g12 + d31*g20 + d32*g21 + d32*0 + d33*g22;
endmodule

module conv2d_winograd_4x4 (
    input  wire signed [7:0] d00,d01,d02,d03, d10,d11,d12,d13, d20,d21,d22,d23, d30,d31,d32,d33,
    input  wire signed [7:0] g00,g01,g02, g10,g11,g12, g20,g21,g22,
    output wire signed [23:0] y00_x4, y01_x4, y10_x4, y11_x4
);
    // Filter transform: T = G * g (4x3), U = T * G^T (4x4) — pure shifts/adds!
    wire signed [10:0] t00 = g00 <<< 1, t01 = g01 <<< 1, t02 = g02 <<< 1;
    wire signed [10:0] t10 = g00+g10+g20, t11 = g01+g11+g21, t12 = g02+g12+g22;
    wire signed [10:0] t20 = g00-g10+g20, t21 = g01-g11+g21, t22 = g02-g12+g22;
    wire signed [10:0] t30 = g20 <<< 1, t31 = g21 <<< 1, t32 = g22 <<< 1;

    wire signed [11:0] u00 = t00<<<1, u01 = t00+t01+t02, u02 = t00-t01+t02, u03 = t02<<<1;
    wire signed [11:0] u10 = t10<<<1, u11 = t10+t11+t12, u12 = t10-t11+t12, u13 = t12<<<1;
    wire signed [11:0] u20 = t20<<<1, u21 = t20+t21+t22, u22 = t20-t21+t22, u23 = t22<<<1;
    wire signed [11:0] u30 = t30<<<1, u31 = t30+t31+t32, u32 = t30-t31+t32, u33 = t32<<<1;

    // Input transform: S = B^T * d (4x4), V = S * B (4x4) — pure adds/subs!
    wire signed [9:0] s00=d00-d20, s01=d01-d21, s02=d02-d22, s03=d03-d23;
    wire signed [9:0] s10=d10+d20, s11=d11+d21, s12=d12+d22, s13=d13+d23;
    wire signed [9:0] s20=d20-d10, s21=d21-d11, s22=d22-d12, s23=d23-d13;
    wire signed [9:0] s30=d10-d30, s31=d11-d31, s32=d12-d32, s33=d13-d33;

    wire signed [10:0] v00=s00-s02, v01=s01+s02, v02=s02-s01, v03=s01-s03;
    wire signed [10:0] v10=s10-s12, v11=s11+s12, v12=s12-s11, v13=s11-s13;
    wire signed [10:0] v20=s20-s22, v21=s21+s22, v22=s22-s21, v23=s21-s23;
    wire signed [10:0] v30=s30-s32, v31=s31+s32, v32=s32-s31, v33=s31-s33;

    // ONLY 16 MULTIPLIES (vs 36 in direct Conv2D — -55.6% DSP48E1!)
    wire signed [22:0] m00=u00*v00, m01=u01*v01, m02=u02*v02, m03=u03*v03;
    wire signed [22:0] m10=u10*v10, m11=u11*v11, m12=u12*v12, m13=u13*v13;
    wire signed [22:0] m20=u20*v20, m21=u21*v21, m22=u22*v22, m23=u23*v23;
    wire signed [22:0] m30=u30*v30, m31=u31*v31, m32=u32*v32, m33=u33*v33;

    // Output transform: P = A^T * M (2x4), Y = P * A (2x2) — pure adds/subs!
    wire signed [23:0] p00=m00+m10+m20, p01=m01+m11+m21, p02=m02+m12+m22, p03=m03+m13+m23;
    wire signed [23:0] p10=m10-m20-m30, p11=m11-m21-m31, p12=m12-m22-m32, p13=m13-m23-m33;

    assign y00_x4 = p00 + p01 + p02;
    assign y01_x4 = p01 - p02 - p03;
    assign y10_x4 = p10 + p11 + p12;
    assign y11_x4 = p11 - p12 - p13;
endmodule

// Gauss Complex Multiply: 3 DSPs instead of 4 (-25% DSP48E1!)
module cmul_4dsp (
    input  wire signed [15:0] a, b, c, d,
    output wire signed [32:0] re, im
);
    assign re = a*c - b*d;
    assign im = a*d + b*c;
endmodule

module cmul_3dsp_gauss (
    input  wire signed [15:0] a, b, c, d,
    output wire signed [32:0] re, im
);
    wire signed [32:0] k1 = c * (a + b);
    wire signed [32:0] k2 = a * (d - c);
    wire signed [32:0] k3 = b * (c + d);
    assign re = k1 - k3;
    assign im = k1 + k2;
endmodule
`default_nettype wire
