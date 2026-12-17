# -*- coding: utf-8 -*-
"""本机分角色演示。单独启动，独立模拟库，标准 server.py 不加载本模块。"""
from contextlib import ExitStack
import html
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
from urllib.parse import urlparse
import webbrowser

import local_env

HOST = "127.0.0.1"
PEOPLE = {"admin": "林知夏", "operator": "陈启航", "viewer": "苏晴"}


def main():
    with tempfile.TemporaryDirectory(prefix="pvom-roles-") as workspace, ExitStack() as cleanup:
        # 在导入 server 之前隔离数据库、外部通道与环境账号。仅当前子进程生效。
        for key in tuple(os.environ):
            if key.startswith("PVOM_"):
                del os.environ[key]
        # V4.9 的服务和数据适配器都会调用 local_env.load()，只允许从空的演示目录读取配置。
        local_env.ROOT = Path(workspace)
        os.environ["PVOM_DB"] = str(Path(workspace) / "simulation.db")
        os.environ["PVOM_HOST"] = HOST
        os.environ["PVOM_GATEWAY_CHANNELS"] = ""
        for service in ("AQ", "CN", "POWER"):
            os.environ[f"PVOM_{service}_MODE"] = "sample"
        presets = {key: secrets.token_urlsafe(12) for key in PEOPLE}
        for key, password in presets.items():
            os.environ["PVOM_" + key.upper()] = password

        import server
        cleanup.callback(server.DB.conn.close)
        admin = server.admin
        if server.DB_PATH.resolve().parent != Path(workspace).resolve():
            raise RuntimeError("演示数据库隔离失败")
        # 数据适配器可能刷新磁盘缓存，演示中的刷新不能改动常规实例。
        cache = Path(workspace)
        for module in (server.air_quality_mod, server.power_baseline_mod, server.cn_services_mod,
                       server.cdse_mod, server.remote_sensing_mod):
            module.CACHE_FILE = cache / module.CACHE_FILE.name
        server.remote_sensing_mod.OVERVIEW_FILE = cache / "overview.png"
        server.weather_mod.EC_FILE = cache / "weather-ec.json"
        # 使用与系统验收相同的白天回放。管理员可以在参数设置中清空该值。
        admin.save_configs([{"key": "weather.replayNow", "value": "2026-12-16T05:00:00Z"}],
                           {"user": "演示初始化", "role": "local"})
        for user in admin.users():
            admin.save_user({"action": "update", "userId": user["id"], "user": {
                "id": user["id"], "username": user["username"], "role": user["role"],
                "name": PEOPLE[user["username"]], "status": "0"
            }}, {"user": "演示初始化", "role": "local"})
        admin.add_config_listener(server.weather_mod.on_config_change)
        server.apply_weather()
        server.recalc_electrical()
        server.trigger_scenario("fuse")
        server.save_state()

        # 仅在专用实例返回非敏感的展示资料。标准前端构建中不包含任何演示密码。
        run = secrets.token_hex(8)
        profiles = [{"username": key, "name": name, "role": admin.ROLE_NAMES[key]}
                    for key, name in PEOPLE.items()]
        meta = html.escape(json.dumps({"run": run, "profiles": profiles}, ensure_ascii=False), quote=True)
        index = server.WEB_DIST / "index.html"
        page = index.read_text(encoding="utf-8").replace(
            "<head>", '<head><meta name="pv-role-demo" content="' + meta + '">', 1
        ).encode("utf-8")

        class DemoHandler(server.Handler):
            def local_request(self):
                return (self.client_address[0] == HOST and
                        self.headers.get("Host") == f"{HOST}:{self.server.server_port}")

            def _web_file(self, path, content_type):
                if path.resolve() != index.resolve():
                    return super()._web_file(path, content_type)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(page)

            def do_GET(self):
                if not self.local_request():
                    return self.send_error(403)
                return super().do_GET()

            def do_POST(self):
                if not self.local_request():
                    return self.send_error(403)
                if urlparse(self.path).path != "/api/demo/preset":
                    return super().do_POST()
                # 只给本机演示页面填入本次启动生成的虚拟密码。没有登录或授予权限的能力。
                if (self.headers.get("Origin") != f"http://{HOST}:{self.server.server_port}"
                        or self.headers.get("X-PV-Demo") != "1"
                        or self.headers.get_content_type() != "application/json"):
                    return self._json({"code": 403, "message": "仅限本机演示页面"}, 403)
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 512:
                        raise ValueError()
                    body = json.loads(self.rfile.read(length))
                    username = body.get("username") if isinstance(body, dict) else None
                    if not isinstance(username, str) or username not in presets:
                        raise ValueError()
                except (ValueError, UnicodeError):
                    return self._json({"code": 400, "message": "请选择有效的演示账号"}, 400)
                return self._json({"code": 0, "data": {"username": username, "password": presets[username]}})

        # 和默认免登录实例分开端口范围。只绑定本机回环，拒绝 LAN 与代理 Host。
        with server.ThreadingHTTPServer((HOST, server.find_port(HOST, 8020, 8040)), DemoHandler) as httpd:
            url = f"http://{HOST}:{httpd.server_port}/login"
            print("光伏巡检 · 本机分角色演示", url, flush=True)
            print("点选角色自动填入临时账号和密码。退出服务后模拟数据和密码将失效。", flush=True)
            threading.Thread(target=server.simulation_loop, daemon=True).start()
            threading.Thread(target=server.weather_mod.ec_loop, daemon=True).start()
            if os.environ.get("NO_BROWSER") != "1":
                threading.Timer(0.8, lambda: webbrowser.open(url)).start()
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
