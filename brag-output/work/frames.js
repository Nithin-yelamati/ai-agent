const { chromium } = require('playwright');
(async () => {
  const [,, html, outDir, fps, dur] = process.argv;
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
  await p.goto('file://' + html); await p.evaluate(() => document.fonts.ready);
  const n = Math.round(parseFloat(dur) * parseInt(fps));
  for (let i = 0; i < n; i++) {
    await p.evaluate(t => window.render(t), i / parseInt(fps));
    await p.screenshot({ path: `${outDir}/f${String(i).padStart(4,'0')}.png` });
  }
  await b.close(); console.log('frames', n);
})();
