# Captions (reference = processed matrix; replace with 'ideal' wording once an ideal matrix is supplied)

**Figure A (Design 03).** Real 4x4 compute-uncompute Gram matrix of four samples (indices 0, 2, 1, 4; classes 0, 0, 1, 1) on IBM Heron r2 ibm_fez (job dc48c3inj2vs73djlu60; 10 circuits x 2048 shots). (a) Reference matrix: the client-side Lindblad-TREX + PSD processed matrix (no ideal matrix was available). (b) Raw hardware matrix. (c) Signed residual dG = G_IBM - G_ref, diverging scale centred at zero. Panels (a,b) share a colour scale. All residuals are negative (-0.021 to -0.110): raw entries lie below the processed ones. The comparison measures the effect of processing, not agreement with theory.

**Figure B (Design 05).** Hardware and reference values of the 10 unique elements of the symmetric matrix, in row-major upper-triangle order. Straight segments are visual guides between discrete elements, not a continuous process. Exact values are tabulated beneath the axis.

**Figure C (Design 10).** Signed residuals dG_ij = G_IBM,ij - G_ref,ij per unique element; zero baseline. All residuals negative.

**Figure D (Design 09).** Parity plot of hardware vs reference for the 10 unique entries; all points lie on or below y = x. Entries are not independent repetitions.

Relative errors (G-ref)/ref range from -0.205 to -0.021 (JSON only, not plotted). Absolute errors (Design 04) equal |dG|, max 0.110.
