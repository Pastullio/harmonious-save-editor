// Builds dist/nms-save-editor.html: inlines the codec and the key mapping into src/app.html.
const fs = require('fs'), path = require('path');
const MAP_DIR = process.env.LIBNOM_MAP || path.join(__dirname, 'vendor/libnom');

function loadMap(file) { return JSON.parse(fs.readFileSync(path.join(MAP_DIR, file), 'utf8')); }
const mb = loadMap('mapping_mbincompiler.json');
const legacy = loadMap('mapping_legacy.json');
// keys newer than libNOM.map's mapping, matched by hand (see its note); always from vendor/libnom
const extra = JSON.parse(fs.readFileSync(path.join(__dirname, 'vendor/libnom/mapping_extra.json'), 'utf8'));

// libNOM splits the list at "UserSettingsData": entries before it are for saves, from it onward for accountdata.
function split(list) { const i = list.findIndex((p) => p.Value === 'UserSettingsData'); return i < 0 ? [list, []] : [list.slice(0, i), list.slice(i)]; }
const save = {}, account = {};
for (const src of [mb.Mapping, legacy.Mapping]) {
  const [s, a] = split(src);
  for (const p of s) if (!(p.Key in save)) save[p.Key] = p.Value;
  for (const p of a) if (!(p.Key in account)) account[p.Key] = p.Value;
}
const known = new Set(Object.values(save));
for (const p of extra.Mapping) if (!(p.Key in save) && !known.has(p.Value)) save[p.Key] = p.Value;
const mapping = { version: mb.libMBIN_version, save, account };

let html = fs.readFileSync(path.join(__dirname, 'src/app.html'), 'utf8');
const codec = fs.readFileSync(path.join(__dirname, 'src/codec.js'), 'utf8');
// Jost (SIL OFL, vendor/fonts/jost) is inlined so the app looks the same offline
const RANGES = {
  latin: 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD',
  'latin-ext': 'U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF',
};
const fonts = [300, 400, 500, 600].flatMap((w) => Object.entries(RANGES).map(([set, range]) => {
  const data = fs.readFileSync(path.join(__dirname, `vendor/fonts/jost/jost-${set}-${w}-normal.woff2`)).toString('base64');
  return `@font-face{font-family:"Jost";font-style:normal;font-display:swap;font-weight:${w};src:url(data:font/woff2;base64,${data}) format("woff2");unicode-range:${range}}`;
})).join('\n');
const icon = 'data:image/png;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/icon.png')).toString('base64');
const logo = 'data:image/webp;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/logo.webp')).toString('base64');
const glyphs = [...'0123456789ABCDEF'].map((d) => JSON.stringify('data:image/png;base64,' + fs.readFileSync(path.join(__dirname, `src/assets/glyphs/g${d}.png`)).toString('base64'))).join(',');
const nmsCore = require('./tools/bundle-nms-core.js');
const systemGen = nmsCore.bundle(), letterMapGz = nmsCore.letterMap();
const hero = 'data:image/webp;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/traveller.webp')).toString('base64');
const updArt = 'data:image/webp;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/updating.webp')).toString('base64');
// the Traveller page's space backgrounds (the owner's pictures, 2026-11-12)
// Harmonious Lens's ready-made reticles (owner 2026-12-23; drawn by tools/reticles.py)
const RETICLES = []; // the Reticle box is gone (owner 2026-12-23); src/assets/reticles kept for when picture swaps work
const reticles = '{' + RETICLES.map((n) => JSON.stringify(n) + ': "data:image/png;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/reticles', n + '.png')).toString('base64') + '"').join(', ') + '}';
const SPACE_BGS = ['eclipse', 'blue-nebula', 'violet-clouds', 'meteor-storm', 'ringed-planets'];
const spaceBgs = '{' + SPACE_BGS.map((n) => JSON.stringify(n) + ': "data:image/webp;base64,' + fs.readFileSync(path.join(__dirname, 'src/assets/backgrounds', n + '.webp')).toString('base64') + '"').join(', ') + '}';
html = html.replace('/*@@FONTS@@*/', () => fonts).replace('@@HERO@@', () => hero).replace('@@UPDART@@', () => updArt).replace('/*@@SPACEBGS@@*/{}', () => spaceBgs).replace('/*@@RETICLES@@*/{}', () => reticles).replace('@@ICON@@', () => icon).replace('@@LOGO@@', () => logo).replace('/*@@GLYPHS@@*/', () => glyphs).replace('/*@@NMSGEN@@*/', () => systemGen).replace('@@LETTERMAP@@', () => letterMapGz).replace('/*@@CODEC@@*/', () => codec).replace('/*@@MAPPING@@*/', () => 'const MAPPING = ' + JSON.stringify(mapping) + ';');
fs.mkdirSync(path.join(__dirname, 'dist'), { recursive: true });
fs.writeFileSync(path.join(__dirname, 'dist/nms-save-editor.html'), html);
fs.writeFileSync(path.join(__dirname, 'desktop/index.html'), html); // embedded into the desktop app
// the user guide (docs/guide): one file with its screenshots inlined, next to the exe and served by the app at /guide
let guide = fs.readFileSync(path.join(__dirname, 'docs/guide/guide.html'), 'utf8');
const shotsUsed = new Set();
guide = guide.replace('/*@@FONTS@@*/', () => fonts).replace(/@@ICON@@/g, () => icon)
  .replace(/src="shots\/([\w-]+)\.webp"/g, (_, n) => { shotsUsed.add(n); return `src="data:image/webp;base64,${fs.readFileSync(path.join(__dirname, 'docs/guide/shots', n + '.webp')).toString('base64')}"`; });
fs.writeFileSync(path.join(__dirname, 'dist/Harmonious Save Editor Guide.html'), guide);
fs.writeFileSync(path.join(__dirname, 'desktop/guide.html'), guide);
console.log('built the guide', (guide.length / 1024).toFixed(0) + ' KB,', shotsUsed.size, 'screenshots');
console.log('built dist/nms-save-editor.html', (html.length / 1024).toFixed(0) + ' KB', 'mapping keys', Object.keys(save).length, 'libMBIN', mb.libMBIN_version);

// The traveller share-code page (owner 2026-12-06): anyone gets their traveller's code from a save in the browser,
// without DryDock or Discord. Same codec and the same code as DryDock's Traveller › Share; only the keys it reads.
{
  const want = ['BaseContext', 'ExpeditionContext', 'ActiveContext', 'PlayerStateData', 'CharacterCustomisationData', 'CustomData', 'DescriptorGroups', 'Colours', 'Palette', 'ColourAlt', 'Colour', 'TextureOptions', 'TextureOptionGroupName', 'TextureOptionName', 'PersistentPlayerBases', 'Owner', 'USN'];
  const keys = {};
  for (const [o, n] of Object.entries(save)) if (want.includes(n) && !(n in keys)) keys[n] = o;
  const missing = want.filter((n) => !(n in keys));
  if (missing.length) throw new Error('traveller code page: no obfuscated key for ' + missing.join(', '));
  // built twice: the Claude-hosted page (links to the gallery site) and the gallery site's front page (posts to its /api)
  const GALLERY_SITE = 'https://harmonious-travellers.netlify.app';
  const themeCss = fs.readFileSync(path.join(__dirname, 'src/pages-theme.css'), 'utf8'), themeJs = fs.readFileSync(path.join(__dirname, 'src/pages-theme.js'), 'utf8');
  const src = fs.readFileSync(path.join(__dirname, 'src/travcode.html'), 'utf8')
    .replace('/*@@PAGETHEME_CSS@@*/', () => themeCss).replace('/*@@PAGETHEME_JS@@*/', () => themeJs)
    .replace('/*@@CODEC@@*/', () => codec).replace('/*@@KEYS@@*/{}', () => JSON.stringify(keys));
  const page = src.replace('@@LOGO@@', () => logo).replace(/@@GALLERY@@/g, GALLERY_SITE + '/gallery.html').replace(/@@HOME@@/g, '#');
  fs.writeFileSync(path.join(__dirname, 'dist/traveller-code.html'), page);
  console.log('built dist/traveller-code.html', (page.length / 1024).toFixed(0) + ' KB');
  const site = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    + '<meta name="description" content="Get your No Man\'s Sky traveller\'s share code from your save, and share it in the traveller gallery."><link rel="icon" href="logo.webp"></head><body>\n'
    + src.replace('@@LOGO@@', 'logo.webp').replace(/@@GALLERY@@/g, 'gallery.html').replace(/@@HOME@@/g, './').replace('/*@@SITE@@*/false', 'true').replace('<meta name="claude:viewport-fit-sides" content="cover">\n', '') + '\n</body></html>\n';
  const pub = path.join(__dirname, 'service/gallery/public');
  fs.writeFileSync(path.join(pub, 'index.html'), site);
  fs.copyFileSync(path.join(__dirname, 'src/assets/logo.webp'), path.join(pub, 'logo.webp'));
  fs.writeFileSync(path.join(pub, 'theme.css'), themeCss); fs.writeFileSync(path.join(pub, 'theme.js'), themeJs);   // the gallery and admin pages link these
  console.log('built service/gallery/public/index.html', (site.length / 1024).toFixed(0) + ' KB');
}
