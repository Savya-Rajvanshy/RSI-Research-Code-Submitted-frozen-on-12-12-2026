#!/usr/bin/env node
/*
 * Minimal static file server (fallback when Python is unavailable).
 *   node scripts/static-server.js <directory> [port]
 */
'use strict';

const fs = require('fs');
const path = require('path');
const http = require('http');

const root = path.resolve(process.argv[2] || '.');
const port = Number(process.argv[3] || 8765);
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.pdf': 'application/pdf', '.png': 'image/png', '.svg': 'image/svg+xml', '.json': 'application/json',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.zip': 'application/zip'
};

http.createServer((req, res) => {
  let rel = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  if (rel.endsWith('/')) rel += 'index.html';
  const file = path.normalize(path.join(root, rel));
  if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('Not found');
    return;
  }
  res.writeHead(200, { 'Content-Type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
}).listen(port, '127.0.0.1', () => {
  console.log('[Project ARIA] Serving ' + root + ' at http://localhost:' + port);
});
