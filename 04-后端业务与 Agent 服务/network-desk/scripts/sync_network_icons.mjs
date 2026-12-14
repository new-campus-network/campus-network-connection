/** Reproduce every application icon from the approved vector brand mark. */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const frontend = path.join(root, 'frontend');
const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
execFileSync(npm, ['run', 'tauri', '--', 'icon', '../assets/brand/icon-manifest.json', '--output', 'src-tauri/icons'], { cwd: frontend, stdio: 'inherit' });
execFileSync(npm, ['run', 'tauri', '--', 'icon', '../assets/brand/network-desk.svg', '--png', '192', '--png', '512', '--output', '../build/brand-sized'], { cwd: frontend, stdio: 'inherit' });
const copy = (from, to) => { fs.mkdirSync(path.dirname(to), { recursive: true }); fs.copyFileSync(from, to); };
const generated = path.join(frontend, 'src-tauri/icons');
copy(path.join(generated, 'icon.ico'), path.join(root, 'icon.ico'));
copy(path.join(generated, 'icon.png'), path.join(root, 'mobile/assets/network-desk.png'));
copy(path.join(root, 'assets/brand/network-desk.svg'), path.join(frontend, 'public/network-desk.svg'));
for (const size of [192, 512]) copy(path.join(root, `build/brand-sized/${size}x${size}.png`), path.join(root, `pwa/icons/campusnet-${size}.png`));
const assets = path.join(root, 'ios/CampusNetCompanion/Resources/Assets.xcassets');
const appIcon = path.join(assets, 'AppIcon.appiconset');
fs.mkdirSync(appIcon, { recursive: true });
const images = [];
for (const filename of fs.readdirSync(path.join(generated, 'ios'))) {
  const match = filename.match(/^AppIcon-(\d+(?:\.\d+)?)(?:x\d+(?:\.\d+)?)?@(\d)x(-1)?\.png$/);
  if (!match) throw new Error(`Unrecognized generated iOS icon: ${filename}`);
  const [, size, scale, duplicate] = match;
  const marketing = size === '512';
  const idiom = marketing ? 'ios-marketing' : (duplicate || scale === '1' || Number(size) > 60 ? 'ipad' : 'iphone');
  images.push({ filename, idiom, size: marketing ? '1024x1024' : `${size}x${size}`, scale: marketing ? '1x' : `${scale}x` });
  copy(path.join(generated, 'ios', filename), path.join(appIcon, filename));
}
fs.writeFileSync(path.join(appIcon, 'Contents.json'), JSON.stringify({ images, info: { version: 1, author: 'xcode' } }, null, 2) + '\n');
fs.writeFileSync(path.join(assets, 'Contents.json'), JSON.stringify({ info: { version: 1, author: 'xcode' } }, null, 2) + '\n');

// iOS requires opaque RGB app-icon PNGs; this only changes PNG channel encoding.
const python = process.env.PYTHON_BIN || (process.platform === 'win32' ? 'python' : 'python3');
execFileSync(python, ['-c', 'from pathlib import Path; from PIL import Image; import sys; [(lambda im,p: im.convert("RGB").save(p))(Image.open(p),p) for p in Path(sys.argv[1]).glob("*.png")]', appIcon], { cwd: root, stdio: 'inherit' });
for (const filename of fs.readdirSync(appIcon).filter(value => value.endsWith('.png'))) copy(path.join(appIcon, filename), path.join(generated, 'ios', filename));
