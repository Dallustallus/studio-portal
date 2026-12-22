/* ITU-R BS.1770-4 integrated loudness (LUFS), the same measurement EBU R128 meters make.

   - K-weighting: the two standard filter stages (high shelf + RLB high-pass), with coefficients
     derived for any sample rate from the analogue prototype (at 48 kHz they equal the tables in the standard).
   - 64-bit maths, 400 ms blocks with 75 % overlap, absolute gate -70 LUFS, relative gate -10 LU.
   - Channel weights: L/R/C = 1, surrounds = 1.41, LFE ignored.

   Verify it any time at /static/selftest/loudness.html (EBU Tech 3341 test signals). */
window.Loudness = (() => {
  /* Bump this whenever the measurement changes, so stored results get re-measured. */
  const VERSION = 3;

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

  const loudOf = (v) => -0.691 + 10 * Math.log10(v);
  const meanOf = (arr) => arr.reduce((a, b) => a + b, 0) / arr.length;

  function percentile(sorted, p) {
    if (!sorted.length) return null;
    const idx = (sorted.length - 1) * p;
    const lo = Math.floor(idx), hi = Math.ceil(idx);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
  }

  /* EBU Tech 3342 loudness range from short-term values (3 s, 100 ms hop). */
  function loudnessRange(shortTerm) {
    const abs = shortTerm.filter((v) => v > -70);
    if (abs.length < 2) return null;
    const power = abs.map((v) => 10 ** ((v + 0.691) / 10));
    const rel = loudOf(meanOf(power)) - 20;
    const kept = abs.filter((v) => v > rel).sort((a, b) => a - b);
    if (kept.length < 2) return null;
    return percentile(kept, 0.95) - percentile(kept, 0.10);
  }

  /* channels: array of Float32Array | Float64Array. Resolves to
     { lufs, shortTermMax, lra, blocks, gated }. Loudness values are null when the file is too short or silent. */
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
    const empty = { lufs: null, shortTermMax: null, lra: null, blocks: 0, gated: 0 };
    if (!sums || sums.length < 4) return empty;

    const z = [];
    for (let j = 0; j + 4 <= sums.length; j++) z.push((sums[j] + sums[j + 1] + sums[j + 2] + sums[j + 3]) / (4 * chunk));
    const abs = z.filter((v) => v > 0 && loudOf(v) > -70);
    if (!abs.length) return { ...empty, blocks: z.length };
    const rel = loudOf(meanOf(abs)) - 10;
    const kept = abs.filter((v) => loudOf(v) > rel);
    const lufs = kept.length ? loudOf(meanOf(kept)) : null;

    const stWin = 30;                                   // 3 s short-term window
    const shortTerm = [];
    if (sums.length >= stWin) {
      for (let j = 0; j + stWin <= sums.length; j++) {
        let acc = 0;
        for (let k = 0; k < stWin; k++) acc += sums[j + k];
        const power = acc / (stWin * chunk);
        if (power > 0) shortTerm.push(loudOf(power));
      }
    }
    const shortTermMax = shortTerm.length ? Math.max(...shortTerm) : null;
    return {
      lufs,
      shortTermMax,
      lra: loudnessRange(shortTerm),
      blocks: z.length,
      gated: kept.length,
    };
  }

  return { VERSION, kCoefficients, channelWeights, measure, loudnessRange };
})();
