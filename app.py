#!/usr/bin/env python3
"""Local browser UI or command-line export. No cloud service or machine connection."""
import argparse
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile

from cam import build_plan, export, generate

ROOT = Path(__file__).resolve().parent


def page(plan=None, files=None):
    html = (ROOT/'index.html').read_text()
    payload = json.dumps(dict(plan=plan, files=files)) if plan else 'null'
    return html.replace('/*INITIAL_DATA*/ null', payload.replace('<', '\\u003c'))


def viewer_page(files=None):
    html = (ROOT/'viewer.html').read_text()
    return html.replace('/*NGC_READER*/', (ROOT/'ngc.js').read_text()).replace(
        '/*VIEWER_FILES*/ {}', json.dumps(files or {}).replace('<', '\\u003c'))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            self.send_bytes(page().encode(), 'text/html; charset=utf-8')
        elif path in ('/viewer', '/viewer.html'):
            files = getattr(self.server, 'generated_files', None)
            if files is None:
                files = {p.name:p.read_text() for p in sorted((ROOT/'output').glob('*_REVIEW.ngc'))}
            self.send_bytes(viewer_page(files).encode(), 'text/html; charset=utf-8')
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != '/api/plan':
            self.send_error(404)
            return
        if self.headers.get('Origin') not in (None, f'http://{self.headers.get("Host")}'):
            self.send_error(403)
            return
        if self.headers.get('Content-Type') != 'application/json':
            self.send_error(415)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 40_000_000:
                raise ValueError('STEP upload must be smaller than 30 MB')
            request = json.loads(self.rfile.read(length))
            name = Path(request['name']).name
            if Path(name).suffix.lower() not in ('.step', '.stp'):
                raise ValueError('Choose a .step or .stp file')
            raw = base64.b64decode(request['data'], validate=True)
            if b'ISO-10303-21' not in raw[:1024]:
                raise ValueError('Not a STEP Part 21 file')
            with tempfile.TemporaryDirectory(prefix='plate-cam-') as folder:
                path = Path(folder)/name
                path.write_bytes(raw)
                preview_only = request.get('preview_only') is True
                if preview_only:
                    orientation = request.get('stock_orientation', 'long_y')
                    if orientation not in ('long_y', 'long_x'):
                        raise ValueError('Invalid preview stock orientation')
                    settings = {'material':'wood','lightening_enabled':False,
                                'stock_orientation':orientation}
                else:
                    settings = request.get('settings')
                plan = build_plan(path, settings)
                files = {} if preview_only else generate(plan)
            if not preview_only:
                self.server.generated_files = files
            self.send_bytes(json.dumps(dict(plan=plan, files=files)).encode(), 'application/json')
        except Exception as exc:
            self.send_bytes(json.dumps(dict(error=str(exc))).encode(), 'application/json', 400)

    def send_bytes(self, data, kind, status=200):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description='STEP plate CAM for LinuxCNC — wood/aluminum prototype')
    parser.add_argument('step', nargs='?', type=Path, help='STEP file for command-line export')
    parser.add_argument('--out', type=Path, default=ROOT/'output')
    parser.add_argument('--settings', type=Path, help='JSON overrides for machining settings')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if args.step:
        settings = json.loads(args.settings.read_text()) if args.settings else None
        plan = export(args.step, args.out, settings)
        (args.out/'preview.html').write_text(page(plan, generate(plan)))
        (args.out/'viewer.html').write_text(viewer_page(generate(plan)))
        print(json.dumps(dict(output=str(args.out.resolve()), stock=plan['stock'],
                              bores=len(plan['bores']), inner=len(plan['inner']),
                              outer=len(plan['outer'])), indent=2))
    else:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
        print(f'Plate CAM: http://127.0.0.1:{args.port} — Ctrl+C to stop', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
