// 聚合门户公共导航脚本：登录态、未读徽章、登录边界、返回路径
// 登录态取自公开接口 /portal/api/session（匿名 200），避免匿名访问受保护的 status 触发 401。
(function () {
  var $ = function (s) { return document.querySelector(s); };

  function goLogin(next) {
    location.href = '/login/?next=' + encodeURIComponent(next || location.pathname + location.search);
  }

  function applyState(logged) {
    var link = $('#loginLink');
    if (link) {
      if (logged) {
        link.textContent = '退出';
        link.onclick = function (e) {
          e.preventDefault();
          fetch('/portal/api/logout', { method: 'POST', credentials: 'same-origin' })
            .then(function () { location.href = '/'; });
        };
      } else {
        link.textContent = '登录';
        link.onclick = function (e) { e.preventDefault(); goLogin(); };
      }
    }

    // 未登录时，受保护模块统一回登录页并带 next
    document.querySelectorAll('[data-auth="1"]').forEach(function (a) {
      if (logged) return;
      a.addEventListener('click', function (e) {
        e.preventDefault();
        goLogin(a.getAttribute('href'));
      });
      a.classList.add('locked');
    });

    if (logged) {
      // 未读徽章：登录后取（status 为受保护接口，此时可用）
      fetch('/portal/api/status', { credentials: 'same-origin' })
        .then(function (r) { return r.json(); })
        .then(function (st) {
          var badge = $('#navUnread');
          if (badge) {
            badge.innerHTML = (st.unread > 0)
              ? '<span class="badge blue">' + st.unread + '</span>' : '';
          }
        })
        .catch(function () {});
    }
  }

  fetch('/portal/api/session', { credentials: 'same-origin' })
    .then(function (r) { return r.json(); })
    .then(function (s) { applyState(!!s.logged_in); })
    .catch(function () { applyState(false); });
})();
