// Builds MGoClean's bookmarklets from mgoblog-clean.user.js and writes them into the setup page:
//   mgoclean.js      the script in bookmarklet mode, served by GitHub Pages
//   the loader       a short bookmark that fetches mgoclean.js, so fixes reach people by themselves
//   bookmarklet.txt  the backup: the whole script inside the bookmark
//   npm i terser   (once, anywhere on NODE_PATH)
//   node mgoclean/build.js
const fs = require('fs');
const path = require('path');
const { minify } = require('terser');

const dir = __dirname;
(async () => {
  let src = fs.readFileSync(path.join(dir, 'mgoblog-clean.user.js'), 'utf8');
  src = src.replace(/^\/\/ ==UserScript==[\s\S]*?\/\/ ==\/UserScript==\s*/, '');
  if (!src.includes("var MODE = 'userscript';")) throw new Error('MODE line not found');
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
  console.log('backup bookmarklet: ' + href.length + ' characters; loader: ' + loader.length);
})();
