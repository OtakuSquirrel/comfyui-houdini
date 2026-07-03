"""
本地常驻服务:接应 ComfyUI 的请求,分发到对应运行模式,回传结果。

零第三方依赖,只用 Python 标准库(http.server),方便迁移和部署。

启动:
    python server.py                 # 默认监听 127.0.0.1:8787
    python server.py --port 9000
    python server.py --host 0.0.0.0  # 对外(本机测试一般不用)
"""

import argparse
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import protocol
import hython_runner
from config import CONFIG

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("ServerRouter")


def handle_run(meta, input_zip):
    """
    处理一次 /run 请求。
    meta: 请求元信息 dict;input_zip: 输入文件的 zip 字节。
    返回 (resp_meta dict, output_zip bytes)。
    """
    user = meta.get("user", "anonymous")
    mode = meta.get("mode", "")
    log.info("run request: user=%s mode=%s", user, mode)

    if mode == protocol.MODE_SCRIPT:
        script = meta.get("script", "")
        if not script.strip():
            return {"ok": False, "log": "", "error": "empty script", "output_names": []}, b""
        result = hython_runner.run_script(script, input_zip, user=user)
        resp_meta = {
            "ok": result.ok,
            "log": result.log,
            "error": result.error,
            "output_names": result.output_names,
        }
        return resp_meta, result.output_zip

    if mode in (protocol.MODE_COMMAND, protocol.MODE_AGENTIC):
        return {"ok": False, "log": "", "error": "mode '%s' not implemented yet" % mode, "output_names": []}, b""

    return {"ok": False, "log": "", "error": "unknown mode: %r" % mode, "output_names": []}, b""


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_frame(self, status, meta, zip_bytes):
        body = protocol.encode_frame(meta, zip_bytes)
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == protocol.ENDPOINT_HEALTH:
            self._send_json(200, {"ok": True, "service": "ServerRouter"})
        else:
            self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != protocol.ENDPOINT_RUN:
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            meta, input_zip = protocol.decode_frame(raw)
        except Exception as e:
            self._send_frame(400, {"ok": False, "error": "bad request: %r" % e, "log": "", "output_names": []}, b"")
            return

        try:
            resp_meta, output_zip = handle_run(meta, input_zip)
        except Exception as e:
            log.exception("handle_run failed")
            resp_meta, output_zip = {"ok": False, "error": "internal error: %r" % e, "log": "", "output_names": []}, b""
        self._send_frame(200, resp_meta, output_zip)

    def log_message(self, fmt, *args):
        # 交给我们自己的 logger,避免默认往 stderr 打两行
        log.info("%s - %s", self.address_string(), fmt % args)


def main():
    # CLI 参数优先级最高;未指定时用配置文件/环境变量的值。
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=CONFIG["host"])
    ap.add_argument("--port", type=int, default=CONFIG["port"])
    args = ap.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    log.info("ServerRouter listening on http://%s:%d", args.host, args.port)
    log.info("hython: %s", hython_runner.HYTHON_EXE)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("shutting down")
        server.shutdown()


if __name__ == "__main__":
    sys.exit(main())
