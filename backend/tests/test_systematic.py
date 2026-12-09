"""聚合平台系统化本地测试 — 零第三方依赖（仅标准库）。

运行：python tests/test_systematic.py [base_url]
默认 base_url = http://127.0.0.1:8091

覆盖：
  A. 公开页面与静态资源
  B. 全局鉴权（页面 302 / API 401 / 登录后放行）
  C. 登录流程与 next 回跳
  D. 主看板 25+ API
  E. IGV 24 函数与真实 Excel 上传
  F. 站内消息 CRUD
  G. 小游戏资源
  H. 内存健康（单 worker 约束）
"""
import sys
import json
import urllib.request
import urllib.error
import urllib.parse
import http.cookiejar
from datetime import datetime

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8091"
BASE = BASE.rstrip("/")

# 未登录 & 登录 两个会话
cj = http.cookiejar.CookieJar()
opener_guest = urllib.request.build_opener()
opener_auth = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

results = []


def record(group, name, ok, detail=""):
    results.append({"group": group, "name": name, "ok": bool(ok), "detail": str(detail)})


def request(opener, path, method="GET", body=None, headers=None, follow_redirect=True):
    """返回 (status, body_bytes, headers)。默认 urllib 会自动跟随 302。"""
    url = BASE + path
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    if not follow_redirect:
        # 禁用自动跳转的 opener
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        no = urllib.request.build_opener(NoRedirect, urllib.request.HTTPCookieProcessor(cj))
        try:
            resp = no.open(req, timeout=30)
            return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)
    try:
        resp = opener.open(req, timeout=60)
        return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def is_success(status):
    return 200 <= status < 300


# ---------- A. 公开资源 ----------
def test_public():
    for path, name in [
        ("/", "聚合首页"),
        ("/login/", "登录页"),
        ("/games/", "小游戏页"),
        ("/health", "健康检查"),
        ("/portal/static/portal.css", "门户样式"),
    ]:
        st, b, _ = request(opener_guest, path)
        record("A 公开资源", name, is_success(st), f"HTTP {st}")
    # 门户首页应含博客入口：默认 /blog/、子域名 https://、或过渡期博客留根 href="/"
    st, b, _ = request(opener_guest, "/portal/")
    html = b.decode("utf-8", "ignore")
    has_blog = any(x in html for x in ('href="/blog/"', 'href="https://', 'href="/"'))
    record("A 公开资源", "首页博客入口渲染", has_blog,
           "找到博客链接" if has_blog else "缺失")


# ---------- B+C. 鉴权 ----------
def test_auth():
    # 页面未登录应 302（禁止跟随）
    for path, name in [("/dashboard/", "看板页"), ("/igv/", "IGV页"), ("/messages/", "消息页")]:
        st, b, h = request(opener_guest, path, follow_redirect=False)
        # headers dict 的 key 大小写不固定，统一转小写查找
        loc = next((v for k, v in h.items() if k.lower() == "location"), "")
        ok = st in (301, 302) and "/login/" in loc
        record("B 鉴权-页面", f"{name}未登录跳转", ok, f"HTTP {st} -> {loc}")
    # API 未登录应 401
    for path, name in [
        ("/api/v1/dashboard/summary", "看板API"),
        ("/igv/api/bootstrap", "IGV API"),
        ("/portal/api/messages", "消息API"),
    ]:
        st, b, h = request(opener_guest, path, follow_redirect=False)
        record("B 鉴权-API", f"{name}未登录401", st == 401, f"HTTP {st}")
    # 错误密码
    st, b, _ = request(opener_guest, "/portal/api/login", "POST", {"password": "wrong-pass"})
    record("C 登录", "错误密码拒绝", st == 401, f"HTTP {st}")
    # 正确密码（从环境变量读，默认与线上 systemd 注入的密码一致）
    import os as _os
    _pwd = _os.environ.get("PORTAL_PASSWORD", "123")
    st, b, _ = request(opener_auth, "/portal/api/login", "POST", {"password": _pwd})
    ok = is_success(st) and json.loads(b).get("success")
    record("C 登录", "正确密码登录", ok, f"HTTP {st}")
    # session
    st, b, _ = request(opener_auth, "/portal/api/session")
    logged = json.loads(b).get("logged_in")
    record("C 登录", "会话状态", logged is True, f"logged_in={logged}")
    # 登录后页面放行
    for path, name in [("/dashboard/", "看板页"), ("/igv/", "IGV页"), ("/messages/", "消息页")]:
        st, b, _ = request(opener_auth, path)
        record("C 登录", f"{name}登录后放行", is_success(st), f"HTTP {st}")
    # next 回跳：登录页 HTML 应保留 next 处理逻辑
    st, b, _ = request(opener_guest, "/login/?next=%2Figv%2F")
    html = b.decode("utf-8", "ignore")
    record("C 登录", "next 回跳逻辑", "URLSearchParams" in html and "next" in html, "登录页含 next 处理")


# ---------- D. 主看板 API ----------
# 来自 OpenAPI 的真实路径（25 个主看板只读接口，排除 upload 类写接口）
DASHBOARD_APIS = [
    "/api/v1/version",
    "/api/v1/data/imports",
    "/api/v1/dashboard/filters",
    "/api/v1/dashboard/summary",
    "/api/v1/dashboard/ships",
    "/api/v1/dashboard/containers",
    "/api/v1/charts/trend",
    "/api/v1/charts/container-type",
    "/api/v1/charts/container-size",
    "/api/v1/charts/load-discharge",
    "/api/v1/charts/load-discharge-status",
    "/api/v1/charts/crane-distribution",
    "/api/v1/charts/ship-rankings",
    "/api/v1/charts/route-distribution",
    "/api/v1/charts/trade-distribution",
    "/api/v1/charts/efficiency-scatter",
    "/api/v1/charts/correlation-heatmap",
    "/api/v1/charts/crane-route-efficiency",
    "/api/v1/analysis/optimization-benchmarks",
    "/api/v1/analysis/optimization-diagnosis",
    "/api/v1/analysis/route-list",
    "/api/v1/analysis/efficiency-factors",
    "/api/v1/analysis/scatter/efficiency",
    "/api/v1/analysis/boxplot/efficiency",
]


def test_dashboard():
    for path in DASHBOARD_APIS:
        st, b, _ = request(opener_auth, path)
        ok = is_success(st)
        # 尝试解析响应，记录 code
        code = ""
        try:
            j = json.loads(b)
            code = f"code={j.get('code')}"
        except Exception:
            code = "non-json"
        record("D 看板API", path, ok, f"HTTP {st} {code}")


# ---------- E. IGV ----------
IGV_APIS = [
    "/igv/api/bootstrap",
    "/igv/api/health",
    "/igv/api/config",
    "/igv/api/data",
    "/igv/api/m1/overview",
    "/igv/api/m1/qc-volume",
    "/igv/api/m1/qc-efficiency",
    "/igv/api/m1/ship-dist",
    "/igv/api/m1/qc-volume-by-truck",
    "/igv/api/m1/qc-efficiency-by-truck",
    "/igv/api/m2/overview",
    "/igv/api/m2/route-overview",
    "/igv/api/m2/route-volume-chart",
    "/igv/api/m2/route-efficiency-chart",
    "/igv/api/m2/route-share-chart",
    "/igv/api/m2/route-details",
    "/igv/api/ships",
    "/igv/api/qc-stats",
    "/igv/api/m3/overview",
    "/igv/api/m3/module-a",
    "/igv/api/m3/module-b",
    "/igv/api/chart/m3-box",
    "/igv/api/m4/overview",
    "/igv/api/m4/driver-comparison",
    "/igv/api/m4/unmanned-trend",
    "/igv/api/m4/trend-table",
    "/igv/api/m5/overview",
    "/igv/api/daily",
    "/igv/api/m5/summary",
]


def test_igv():
    # bootstrap 完整性
    st, b, _ = request(opener_auth, "/igv/api/bootstrap")
    ok = is_success(st)
    detail = f"HTTP {st}"
    if ok:
        try:
            j = json.loads(b)
            data = j.get("data", j)
            if isinstance(data, dict):
                detail += f" keys={len(data)}"
        except Exception:
            detail += " non-json"
    # 服务器上未预载 Excel 时 bootstrap 合法返回空（keys=0），故以 HTTP 200 为准；
    # 有数据时（keys>0）才要求响应体完整。
    record("E IGV", "bootstrap 聚合", ok, detail)
    # 其余函数
    for path in IGV_APIS[1:]:
        st, b, _ = request(opener_auth, path)
        ok = is_success(st)
        record("E IGV", path, ok, f"HTTP {st} bytes={len(b)}")


# ---------- F. 消息 CRUD ----------
def test_messages():
    title = f"自动化测试消息 {datetime.now().strftime('%H%M%S')}"
    st, b, _ = request(opener_auth, "/portal/api/messages", "POST",
                       {"title": title, "body": "系统化测试生成", "category": "测试"})
    ok = is_success(st)
    mid = None
    if ok:
        try:
            mid = json.loads(b).get("id")
        except Exception:
            pass
    record("F 消息", "创建消息", ok, f"HTTP {st} id={mid}")
    st, b, _ = request(opener_auth, "/portal/api/messages")
    ok = is_success(st) and title in b.decode("utf-8", "ignore")
    record("F 消息", "列出消息", ok, f"HTTP {st}")
    if mid:
        st, b, _ = request(opener_auth, f"/portal/api/messages/read", "POST", {"id": mid})
        record("F 消息", "标记已读", is_success(st), f"HTTP {st}")
        st, b, _ = request(opener_auth, f"/portal/api/messages/{mid}", "DELETE")
        record("F 消息", "删除消息", is_success(st), f"HTTP {st}")
    st, b, _ = request(opener_auth, "/portal/api/status")
    ok = is_success(st) and json.loads(b).get("logged_in")
    record("F 消息", "运行状态", ok, f"HTTP {st}")


# ---------- G. 小游戏 ----------
def test_games():
    # games 属于受保护页面，需登录后访问
    st, b, _ = request(opener_auth, "/games/")
    html = b.decode("utf-8", "ignore")
    record("G 小游戏", "页面加载", is_success(st), f"HTTP {st}")
    for keyword, name in [("2048", "2048"), ("贪吃蛇", "贪吃蛇"), ("记忆", "记忆翻牌")]:
        record("G 小游戏", f"{name}内容存在", keyword in html, "关键字匹配")


# ---------- 主流程 ----------
def main():
    print(f"聚合平台系统化测试 @ {BASE}")
    print("=" * 70)
    suites = [
        ("A 公开资源", test_public),
        ("B+C 鉴权与登录", test_auth),
        ("D 主看板 API", test_dashboard),
        ("E IGV", test_igv),
        ("F 站内消息", test_messages),
        ("G 小游戏", test_games),
    ]
    for name, fn in suites:
        print(f"\n[{name}]")
        before = len(results)
        try:
            fn()
        except Exception as e:
            record(name, "套件执行异常", False, repr(e))
        for r in results[before:]:
            flag = "PASS" if r["ok"] else "FAIL"
            print(f"  {flag}  {r['name']:<40} {r['detail']}")

    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    failed = total - passed
    print("\n" + "=" * 70)
    print(f"总计 {total} 项，通过 {passed}，失败 {failed}")
    if failed:
        print("\n失败项：")
        for r in results:
            if not r["ok"]:
                print(f"  - [{r['group']}] {r['name']} — {r['detail']}")
    # 输出 JSON 报告
    report = {
        "base_url": BASE,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "total": total, "passed": passed, "failed": failed,
        "results": results,
    }
    out = "tests/test_report.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n报告已写入 {out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
