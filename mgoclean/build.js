// Builds the bookmarklet from mgoblog-clean.user.js and writes it into the setup page.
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
  const page = fs.readFileSync(path.join(dir, 'setup.src.html'), 'utf8').split('__BOOKMARKLET__').join(href);
  fs.writeFileSync(path.join(dir, 'index.html'), page);
  console.log('bookmarklet: ' + href.length + ' characters');
})();
