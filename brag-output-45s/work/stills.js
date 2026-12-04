const { chromium } = require('playwright');
(async () => {
  const [,, html, outDir, ...times] = process.argv;
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
  await p.goto('file://' + html); await p.evaluate(() => document.fonts.ready);
  for (const t of times) { await p.evaluate(t => window.render(t), parseFloat(t)); await p.screenshot({ path: `${outDir}/still-${t}.png` }); }
  await b.close();
})();
