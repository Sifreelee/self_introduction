// 在真实浏览器验证地图卡片、替换照片和照片链接的目标一致。
const fs = require('fs');
const path = require('path');
const http = require('http');
const {spawn} = require('child_process');
const assert = require('assert');
const root = path.resolve(__dirname, '..');
const work = fs.mkdtempSync(path.join(__dirname, '.test-work/journey-navigation-'));
const profile = path.join(work, 'profile');
const server = http.createServer((req, res) => {
  const file = path.resolve(root, '.' + decodeURIComponent(new URL(req.url, 'http://localhost').pathname));
  if (!file.startsWith(root + path.sep) && file !== root) { res.writeHead(403); res.end(); return; }
  const target = file === root ? path.join(root, 'index.html') : file;
  fs.stat(target, (err, stat) => {
    if (err || !stat.isFile()) { res.writeHead(404); res.end(); return; }
    const mime = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.jpg': 'image/jpeg'};
    res.setHeader('Content-Type', mime[path.extname(target)] || 'application/octet-stream');
    fs.createReadStream(target).pipe(res);
  });
});
let browser, socket, seq = 0;
const pending = new Map();
const errors = [];
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitFor(fn) {
  const end = Date.now() + 15000;
  while (Date.now() < end) { if (await fn()) return; await delay(100); }
  throw Error('Browser check timed out');
}
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    const timeout = setTimeout(() => { pending.delete(id); reject(Error('CDP timed out: ' + method)); }, 5000);
    pending.set(id, {resolve: value => { clearTimeout(timeout); resolve(value); }, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function showProvince(pid) {
  await evaluate(`openCityMap();document.querySelector('.province-fill[data-pid="${pid}"]').dispatchEvent(new MouseEvent('mouseenter'))`);
}
async function checkCard(index) {
  const card = await evaluate(`(() => {
    const link = document.querySelectorAll('a.province-sample')[${index}];
    const gi = +link.dataset.album;
    return {src: link.querySelector('img').getAttribute('src'), album: SITE_DATA.photos[gi].city, href: link.href};
  })()`);
  assert.equal(new URL(card.href).searchParams.get('photo'), card.src);
  assert.equal(new URL(card.href).searchParams.get('album'), card.album);
  await evaluate(`document.querySelectorAll('a.province-sample')[${index}].click()`);
  assert(await evaluate(`!document.getElementById('city-map-modal').classList.contains('open')`));
  assert(await evaluate(`document.getElementById('album-browser').classList.contains('open')`));
  assert(await evaluate(`document.getElementById('lightbox').classList.contains('open')`));
  assert.equal(await evaluate(`document.getElementById('lightbox-img').getAttribute('src')`), card.src);
  assert.equal(await evaluate(`document.getElementById('album-browser-title').textContent`), card.album);
  await evaluate('closeLightbox()');
  assert(await evaluate(`document.getElementById('album-browser').classList.contains('open')`));
  await evaluate('closeAlbumBrowser()');
  return card;
}
(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  browser = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-background-networking', '--disable-extensions',
    '--no-first-run', '--no-default-browser-check', '--disable-crash-reporter',
    '--user-data-dir=' + profile, '--disk-cache-dir=' + path.join(work, 'cache'),
    '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', 'about:blank'
  ], {windowsHide: true, stdio: 'ignore', env: {...process.env, TEMP: work, TMP: work}});
  const portFile = path.join(profile, 'DevToolsActivePort');
  await waitFor(() => fs.existsSync(portFile));
  const port = fs.readFileSync(portFile, 'utf8').split('\n')[0];
  const targets = await (await fetch('http://127.0.0.1:' + port + '/json/list', {signal: AbortSignal.timeout(5000)})).json();
  socket = new WebSocket(targets.find(item => item.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, {once: true});
    socket.addEventListener('error', reject, {once: true});
  });
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails);
    const task = pending.get(message.id);
    if (!task) return;
    pending.delete(message.id);
    message.error ? task.reject(Error(JSON.stringify(message.error))) : task.resolve(message.result);
  });
  await send('Page.enable');
  await send('Runtime.enable');
  const url = 'http://127.0.0.1:' + server.address().port + '/';
  await send('Page.navigate', {url});
  await waitFor(() => evaluate('Boolean(window.initMapExplorer)'));
  for (let i = 0; i < 9; i++) {
    await showProvince('CNBJ');
    await checkCard(i);
  }
  await showProvince('CNSD');
  const ordinaryCount = await evaluate(`document.querySelectorAll('a.province-sample').length`);
  assert(ordinaryCount > 0);
  for (let i = 0; i < ordinaryCount; i++) {
    await showProvince('CNSD');
    await checkCard(i);
  }
  const replacement = await evaluate(`(() => {
    const groups = SITE_DATA.photos.filter(g => JOURNEY_CONFIG.cityAlbums['北京'].includes(g.city));
    const old = JOURNEY_CONFIG.cityPhotoSlots['北京'];
    const group = groups.find(g => g.photos.some(p => !old.includes(p.src)));
    const photo = group.photos.find(p => !old.includes(p.src));
    JOURNEY_CONFIG.cityPhotoSlots['北京'][0] = photo.src;
    group.photos.reverse();
    return {src: photo.src, album: group.city};
  })()`);
  await showProvince('CNBJ');
  const replaced = await checkCard(0);
  assert.equal(replaced.src, replacement.src);
  assert.equal(replaced.album, replacement.album);
  await send('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await showProvince('CNBJ');
  await checkCard(0);
  await send('Page.navigate', {url: replaced.href});
  await waitFor(() => evaluate(`document.getElementById('lightbox').classList.contains('open')`));
  assert.equal(await evaluate(`document.getElementById('lightbox-img').getAttribute('src')`), replacement.src);
  assert.equal(await evaluate(`document.getElementById('album-browser-title').textContent`), replacement.album);
  const invalid = new URL(replaced.href);
  invalid.searchParams.set('photo', 'assets/missing-photo.jpg');
  await send('Page.navigate', {url: invalid.href});
  await waitFor(() => evaluate(`document.getElementById('album-browser').classList.contains('open')`));
  assert(!await evaluate(`document.getElementById('lightbox').classList.contains('open')`));
  assert.deepStrictEqual(errors, []);
  console.log('Journey navigation passed: all 9 Beijing slots, ordinary cities, replacement, reordering, mobile, photo links and missing-photo fallback.');
})().catch(error => { console.error(error); process.exitCode = 1; }).finally(async () => {
  try { if (socket && socket.readyState === 1) { await send('Browser.close'); socket.close(); } } catch (_) {}
  if (browser && !browser.killed) browser.kill();
  server.close();
});
