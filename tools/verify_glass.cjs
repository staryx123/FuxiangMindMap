// Run with Node and Playwright; screenshots use an isolated, temporary profile.
const { chromium } = require('playwright');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
const fs = require('node:fs');
const { PNG } = require('pngjs');
const root = path.resolve(__dirname, '..');
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(pathToFileURL(path.join(root, 'index.html')).href);
    await page.addStyleTag({ content: '*,*::before,*::after{animation:none!important;transition:none!important}' });
    await page.evaluate(wallpaper => {
      window.setGalleryImages([wallpaper]);
      document.querySelector('#empty-state').classList.add('hidden');
      document.querySelector('#bubble-layer').innerHTML =
        '<div class="bubble" style="left:290px;top:330px;width:240px;height:240px;font-size:22px"><span class="bubble-text">今天的想法<br>慢慢整理</span><time class="bubble-time">10/03 09:30</time></div>' +
        '<div class="bubble selected" style="left:680px;top:490px;width:290px;height:290px;font-size:24px"><span class="bubble-text">透明的中心<br>弯曲的边缘</span><time class="bubble-time">10/03 09:31</time></div>';
      document.querySelector('#bubble-index-list').innerHTML = '<button class="bubble-index-item active"><span>今天的想法</span><time>09:30</time></button><button class="bubble-index-item"><span>透明的中心</span><time>09:31</time></button>';
    }, pathToFileURL(path.join(root, '图库', '01_青岚远山.png')).href);
    await page.evaluate(async () => {
      const img = new Image();
      img.src = document.querySelector('.wallpaper.active').style.backgroundImage.slice(5,-2);
      await img.decode();
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    });
    fs.mkdirSync(path.join(root, 'artifacts'), { recursive: true });
    await page.screenshot({ path: path.join(root, 'artifacts/liquid-glass-preview.png') });
    await page.addStyleTag({ content: `
      #app { background:repeating-linear-gradient(90deg,#f4f4f4 0 12px,#30404a 12px 24px)!important; }
      .wallpaper,.ambient,.noise,.topbar,.composer,.bubble-index,.bubble::before,.bubble::after { display:none!important; }
      .bubble { background:transparent!important; box-shadow:none!important; border:0!important; filter:none!important; backdrop-filter:var(--bubble-refraction)!important; }
      .bubble > * { visibility:hidden; }
    ` });
    await page.screenshot({ path: path.join(root, 'artifacts/refraction-on.png') });
    await page.addStyleTag({ content: '.bubble{backdrop-filter:none!important}' });
    await page.screenshot({ path: path.join(root, 'artifacts/refraction-off.png') });
    const read = name => PNG.sync.read(fs.readFileSync(path.join(root, 'artifacts', name)));
    const bent = read('refraction-on.png'), plain = read('refraction-off.png');
    let edge = 0, centre = 0;
    for (let y = 215; y < 445; y++) for (let x = 175; x < 405; x++) {
      const r = Math.hypot(x - 290, y - 330), i = (y * bent.width + x) * 4;
      const changed = [0,1,2].reduce((sum, c) => sum + Math.abs(bent.data[i+c] - plain.data[i+c]), 0) > 35;
      if (changed && r > 97 && r < 117) edge++;
      if (changed && r < 75) centre++;
    }
    if (edge < 500 || centre > 500) throw new Error(`Refraction failed: edge=${edge}, centre=${centre}`);
    await page.evaluate(() => document.querySelector('#bubble-layer').replaceChildren());
    const leftovers = await page.locator('filter[id^="bubble-instance-"]').count();
    if (leftovers) throw new Error('Removed bubbles leaked refraction filters');
    if (errors.length) throw new Error(errors.join('\n'));
    console.log(JSON.stringify({ edgePixelsBent: edge, centrePixelsChanged: centre, jsErrors: errors.length, leakedFilters: leftovers }));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
