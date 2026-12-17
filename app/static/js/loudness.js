/* ITU-R BS.1770-4 integrated loudness (LUFS), the same measurement EBU R128 meters make.

   - K-weighting: the two standard filter stages (high shelf + RLB high-pass), with coefficients
     derived for any sample rate from the analogue prototype (at 48 kHz they equal the tables in the standard).
   - 64-bit maths, 400 ms blocks with 75 % overlap, absolute gate -70 LUFS, relative gate -10 LU.
   - Channel weights: L/R/C = 1, surrounds = 1.41, LFE ignored.

   Verify it any time at /static/selftest/loudness.html (EBU Tech 3341 test signals). */
window.Loudness = (() => {
  /* Bump this whenever the measurement changes, so stored results get re-measured. */
  const VERSION = 2;

  function kCoefficients(fs) {
    // stage 1: high shelf (head-related), stage 2: RLB high-pass
    const f1 = 1681.974450955533, G = 3.999843853973347, Q1 = 0.7071752369554196;
    let K = Math.tan(Math.PI * f1 / fs);
    const Vh = 10 ** (G / 20), Vb = Vh ** 0.4996667741545416;
    let a0 = 1 + K / Q1 + K * K;
    const s1 = {
      b0: (Vh + Vb * K / Q1 + K * K) / a0,
      b1: 2 * (K * K - Vh) / a0,
      b2: (Vh - Vb * K / Q1 + K * K) / a0,
      a1: 2 * (K * K - 1) / a0,
      a2: (1 - K / Q1 + K * K) / a0,
    };
    const f2 = 38.13547087602444, Q2 = 0.5003270373238773;
    K = Math.tan(Math.PI * f2 / fs);
    a0 = 1 + K / Q2 + K * K;
    const s2 = { a1: 2 * (K * K - 1) / a0, a2: (1 - K / Q2 + K * K) / a0 };   // numerator is 1, -2, 1
    return { s1, s2 };
  }

  /* Energy (sum of squares of the K-weighted signal) of each consecutive `chunk` samples. */
  function chunkEnergy(x, fs, chunk) {
    const { s1, s2 } = kCoefficients(fs);
    const { b0, b1, b2, a1, a2 } = s1;
    const c1 = s2.a1, c2 = s2.a2;
    const nChunks = Math.floor(x.length / chunk);
    const out = new Float64Array(nChunks);
    let xa = 0, xb = 0, ya = 0, yb = 0;   // stage 1 history
    let pa = 0, pb = 0, za = 0, zb = 0;   // stage 2 history
    let idx = 0;
    for (let j = 0; j < nChunks; j++) {
      let acc = 0;
      for (let end = idx + chunk; idx < end; idx++) {
        const x0 = x[idx];
        const y0 = b0 * x0 + b1 * xa + b2 * xb - a1 * ya - a2 * yb;
        xb = xa; xa = x0; yb = ya; ya = y0;
        const z0 = y0 - 2 * pa + pb - c1 * za - c2 * zb;
        pb = pa; pa = y0; zb = za; za = z0;
        acc += z0 * z0;
      }
      out[j] = acc;
    }
    return out;
  }

  /* Which channels count, and how much. Web Audio orders 5.1 as L R C LFE Ls Rs. */
  function channelWeights(n) {
    if (n === 1) return [1];
    if (n === 2) return [1, 1];
    if (n === 4) return [1, 1, 1.41, 1.41];
    if (n === 6) return [1, 1, 1, 0, 1.41, 1.41];
    return Array.from({ length: n }, (_, i) => (i < 2 ? 1 : 0));
  }

  const pause = () => new Promise((r) => setTimeout(r, 0));

  /* channels: array of Float32Array | Float64Array. Resolves to
     { lufs (number | null when silent / shorter than one block), blocks, gated } */
  async function measure(channels, fs) {
    const chunk = Math.round(fs * 0.1);                 // 100 ms hop; a block is 4 chunks = 400 ms
    const weights = channelWeights(channels.length);
    let sums = null;
    for (let c = 0; c < channels.length; c++) {
      if (!weights[c]) continue;
      const e = chunkEnergy(channels[c], fs, chunk);
      if (!sums) sums = new Float64Array(e.length);
      for (let j = 0; j < e.length; j++) sums[j] += weights[c] * e[j];
      await pause();                                    // keep the page responsive on long files
    }
    if (!sums || sums.length < 4) return { lufs: null, blocks: 0, gated: 0 };

    const z = [];
    for (let j = 0; j + 4 <= sums.length; j++) z.push((sums[j] + sums[j + 1] + sums[j + 2] + sums[j + 3]) / (4 * chunk));
    const loud = (v) => -0.691 + 10 * Math.log10(v);
    const mean = (arr) => arr.reduce((a, b) => a + b, 0) / arr.length;
    const abs = z.filter((v) => v > 0 && loud(v) > -70);
    if (!abs.length) return { lufs: null, blocks: z.length, gated: 0 };
    const rel = loud(mean(abs)) - 10;
    const kept = abs.filter((v) => loud(v) > rel);
    return { lufs: kept.length ? loud(mean(kept)) : null, blocks: z.length, gated: kept.length };
  }

  return { VERSION, kCoefficients, channelWeights, measure };
})();
