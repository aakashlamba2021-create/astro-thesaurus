// Optional static server for the frontend pages. websocket_server.py already
// serves the main page at http://localhost:8000, so Node.js is not required.
const http = require('http');
const fs = require('fs');
const path = require('path');

const PORT = Number(process.env.PORT) || 3000;
const HOST = process.env.ASTRO_HOST || '127.0.0.1';

// Only these files are served. The project folder also holds source code, the
// git history and the database, which must not be readable over HTTP.
const FILES = {
  '/': 'index_rebound.html',
  '/index_rebound.html': 'index_rebound.html',
  '/index_v2.html': 'index_v2.html',
};

const server = http.createServer(function (req, res) {
  function fail(code, text) {
    res.writeHead(code, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end(text);
  }
  if (req.method !== 'GET' && req.method !== 'HEAD') return fail(405, 'Method not allowed');
  const urlPath = req.url.split(/[?#]/)[0];
  if (!Object.prototype.hasOwnProperty.call(FILES, urlPath)) return fail(404, 'Not found');

  fs.readFile(path.join(__dirname, FILES[urlPath]), function (err, data) {
    if (err) return fail(500, 'File could not be read');
    res.writeHead(200, {
      'Content-Type': 'text/html; charset=utf-8',
      'X-Content-Type-Options': 'nosniff',
      'Cache-Control': 'no-cache',
    });
    res.end(req.method === 'HEAD' ? undefined : data);
  });
});

server.on('error', function (err) {
  console.error(err.code === 'EADDRINUSE'
    ? '  Port ' + PORT + ' is already in use. Set another one with the PORT variable.'
    : '  ' + err.message);
  process.exit(1);
});

server.listen(PORT, HOST, function () {
  console.log('');
  console.log('  ╔══════════════════════════════════════╗');
  console.log('  ║   ASTRO THESAURUS v2.0               ║');
  console.log('  ╚══════════════════════════════════════╝');
  console.log('     Frontend: http://localhost:' + server.address().port);
  console.log('     API:      http://localhost:8000');
  console.log('');
  console.log('  Make sure websocket_server.py is running!');
  console.log('');
});
