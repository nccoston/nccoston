// Builds MGoClean's bookmarklets from mgoblog-clean.user.js and writes them into the setup page:
//   mgoclean.js      the script in bookmarklet mode, served by GitHub Pages
//   the loader       a short bookmark that fetches mgoclean.js, so fixes reach people by themselves
//   bookmarklet.txt  the backup: the whole script inside the bookmark
//   extension/       the Chrome extension (manifest, readable script, icons), zipped as mgoclean-extension.zip
//   npm i terser   (once, anywhere on NODE_PATH)
//   node mgoclean/build.js
const fs = require('fs');
const path = require('path');
const { minify } = require('terser');
const { execFileSync } = require('child_process');

const dir = __dirname;
(async () => {
  let src = fs.readFileSync(path.join(dir, 'mgoblog-clean.user.js'), 'utf8');
  const version = (src.match(/@version\s+(\S+)/) || [])[1];
  const description = (src.match(/@description\s+(.+)/) || [])[1].trim();
  src = src.replace(/^\/\/ ==UserScript==[\s\S]*?\/\/ ==\/UserScript==\s*/, '');
  if (!src.includes("var MODE = 'userscript';")) throw new Error('MODE line not found');

  // The extension runs the script as written (userscript mode: on by itself, with Original / Clean view).
  const ext = path.join(dir, 'extension');
  fs.writeFileSync(path.join(ext, 'mgoclean.js'), src);
  const manifest = {
    manifest_version: 3,
    name: 'MGoClean',
    version,
    description,
    homepage_url: 'https://nccoston.github.io/nccoston/mgoclean/',
    icons: { 16: 'icons/icon16.png', 32: 'icons/icon32.png', 48: 'icons/icon48.png', 128: 'icons/icon128.png' },
    content_scripts: [{
      matches: ['https://mgoblog.com/*', 'https://www.mgoblog.com/*'],
      js: ['mgoclean.js'],
      run_at: 'document_start'
    }]
  };
  if (description.length > 132) throw new Error('Chrome allows 132 characters of description; this is ' + description.length);
  fs.writeFileSync(path.join(ext, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
  const zip = path.join(dir, 'mgoclean-extension.zip');
  if (fs.existsSync(zip)) fs.unlinkSync(zip);
  execFileSync('python3', ['-I', '-m', 'zipfile', '-c', zip, 'manifest.json', 'mgoclean.js', 'icons'], { cwd: ext });

  src = src.replace("var MODE = 'userscript';", "var MODE = 'bookmarklet';");

  const out = await minify(src, { compress: { passes: 2 }, mangle: true, format: { comments: false } });
  // Collapse the CSS template's whitespace too.
  const code = out.code.replace(/`([^`]*)`/g, (m, css) => '`' + css.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ').replace(/\s*([{};:,>])\s*/g, '$1') + '`');
  const href = 'javascript:' + encodeURIComponent(code);

  fs.writeFileSync(path.join(dir, 'bookmarklet.txt'), href + '\n');
  fs.writeFileSync(path.join(dir, 'mgoclean.js'), code + '\n');

  // Cache-busted by the hour, so a fix is live within an hour of being pushed.
  const loader = 'javascript:' + encodeURIComponent("(function(){var s=document.createElement('script');" +
    "s.src='https://nccoston.github.io/nccoston/mgoclean/mgoclean.js?v='+Math.floor(Date.now()/36e5);" +
    "s.onerror=function(){alert('MGoClean could not load. Use the backup bookmark from the setup page.')};" +
    "document.body.appendChild(s)})()");

  const page = fs.readFileSync(path.join(dir, 'setup.src.html'), 'utf8')
    .split('__BOOKMARKLET__').join(href)
    .split('__LOADER__').join(loader);
  fs.writeFileSync(path.join(dir, 'index.html'), page);
  console.log('extension ' + version + ' zipped; backup bookmarklet: ' + href.length + ' characters; loader: ' + loader.length);
})();
