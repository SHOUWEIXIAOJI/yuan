"""聚合门户页面路由与静态资源挂载。

导航、未读徽章、返回路径统一在渲染层注入，
子页面只保留自己的内容区，避免四个应用各写一套顶栏。
"""
import os
import logging
import re

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.version import __version__
from app.portal import auth

logger = logging.getLogger(__name__)

# 统一导航项：(key, 文案, 固定路径)。home/blog 用环境变量解析后的地址。
NAV_ITEMS = (
    ("home", "首页", None),
    ("dashboard", "数据分析", "/dashboard/"),
    ("igv", "IGV 看板", "/igv/"),
    ("blog", "博客", None),
    ("messages", "通知中心", "/messages/"),
    ("stock", "持仓看板", "/stock/"),
    ("games", "小游戏", "/games/"),
)
AUTH_REQUIRED = ("dashboard", "igv", "messages", "stock", "games")


def build_nav(active: str, logged: bool, home: str, blog: str) -> str:
    links = []
    for key, label, fixed in NAV_ITEMS:
        href = home if key == "home" else blog if key == "blog" else fixed
        classes = []
        if key == active:
            classes.append("active")
        if key in AUTH_REQUIRED and not logged:
            classes.append("locked")
        attr = ' data-auth="1"' if key in AUTH_REQUIRED else ""
        badge = ' <span id="navUnread"></span>' if key == "messages" else ""
        cls = ' class="%s"' % " ".join(classes) if classes else ""
        links.append('<a href="%s"%s%s>%s%s</a>' % (href, cls, attr, label, badge))

    login_link = ('<a href="#" id="loginLink">退出</a>' if logged
                  else '<a href="#" id="loginLink">登录</a>')
    return (
        '<header class="topbar">'
        '<div class="brand">守卫一方 <small>综合聚合平台</small></div>'
        '<nav>' + "".join(links) + login_link + '</nav>'
        '</header>'
    )


def register_portal(app: FastAPI, static_dir: str) -> None:
    """注册门户页面。必须在 SPA fallback 之前调用（路由按注册顺序匹配）。"""

    def render(name: str, active: str = "", request: Request = None):
        path = os.path.join(static_dir, name)
        with open(path, "r", encoding="utf-8") as f:
            html = f.read()

        blog_url = os.environ.get("PORTAL_BLOG_URL", "/blog/").rstrip("/") + "/"
        portal_home = os.environ.get("PORTAL_HOME_URL", "/").rstrip("/") or "/"
        portal_home = portal_home + "/" if portal_home != "/" else "/"
        logged = bool(request is not None and auth.is_logged_in(request))

        html = html.replace("__PORTAL_VERSION__", __version__)
        html = html.replace("__BLOG_URL__", blog_url)
        html = html.replace("__PORTAL_HOME__", portal_home)

        # 登录页保持轻量，不注入整条导航；
        # 自包含页面（data-selfnav，如新版博客首页）保留自己的顶栏，仅注入导航脚本
        if name != "login.html":
            self_nav = 'data-selfnav="1"' in html
            if not self_nav:
                nav = build_nav(active, logged, portal_home, blog_url)
                html = re.sub(r'<header class="topbar">.*?</header>', nav, html,
                              count=1, flags=re.S)
            if (not self_nav and active and active != "home"
                    and '<div class="wrap">' in html):
                crumb = ('<div class="wrap">\n'
                         '<div class="crumb"><a href="%s">← 返回平台首页</a></div>'
                         % portal_home)
                html = html.replace('<div class="wrap">', crumb, 1)
            html = html.replace(
                "</body>",
                '<script src="/portal/static/portal-nav.js?v=__PORTAL_VERSION__"></script>\n</body>',
                1,
            )
            # 注入脚本后再替换一次版本号
            html = html.replace("__PORTAL_VERSION__", __version__)

        return HTMLResponse(content=html)

    app.mount("/portal/static", StaticFiles(directory=os.path.join(static_dir, "css")), name="portal_css")
    app.mount("/portal/assets", StaticFiles(directory=static_dir), name="portal_assets")

    @app.get("/", include_in_schema=False)
    @app.get("/portal/", include_in_schema=False)
    def portal_index(request: Request):
        return render("index.html", active="home", request=request)

    @app.get("/portal", include_in_schema=False)
    def portal_no_slash():
        return RedirectResponse("/portal/")

    @app.get("/login/", include_in_schema=False)
    def login_page():
        return render("login.html")

    @app.get("/login", include_in_schema=False)
    def login_page_no_slash():
        return RedirectResponse("/login/")

    @app.get("/messages/", include_in_schema=False)
    def messages_page(request: Request):
        if not auth.is_logged_in(request):
            return RedirectResponse("/login/")
        return render("messages.html", active="messages", request=request)

    @app.get("/messages", include_in_schema=False)
    def messages_no_slash(request: Request):
        return RedirectResponse("/messages/")

    @app.get("/games/", include_in_schema=False)
    def games_page(request: Request):
        return render("games.html", active="games", request=request)

    @app.get("/games", include_in_schema=False)
    def games_no_slash():
        return RedirectResponse("/games/")

    @app.get("/stock/", include_in_schema=False)
    def stock_page(request: Request):
        if not auth.is_logged_in(request):
            return RedirectResponse("/login/")
        return render("stock.html", active="stock", request=request)

    @app.get("/stock", include_in_schema=False)
    def stock_no_slash(request: Request):
        return RedirectResponse("/stock/")

    @app.get("/stock/board", include_in_schema=False)
    def stock_board(request: Request):
        """返回持仓看板原始 HTML，供框架页 iframe 内嵌。受全局鉴权保护。"""
        board_file = os.environ.get(
            "PORTAL_STOCK_BOARD",
            "/www/wwwroot/stock-dashboard/持仓操作看板.html",
        )
        try:
            with open(board_file, "r", encoding="utf-8") as f:
                html = f.read()
            return HTMLResponse(content=html)
        except FileNotFoundError:
            return HTMLResponse(
                content="<p style='padding:24px;font-family:sans-serif'>"
                        "看板尚未生成或文件路径配置有误。</p>",
                status_code=404,
            )

    logger.info("[Portal] 页面路由已注册（统一导航 / /login/ /messages/ /stock/ /games/）")
