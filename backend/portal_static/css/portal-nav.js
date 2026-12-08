// 聚合门户公共导航脚本：登录态、未读徽章、登录边界、返回路径
(function () {
  var $ = function (s) { return document.querySelector(s); };

  function goLogin(next) {
    location.href = '/login/?next=' + encodeURIComponent(next || location.pathname + location.search);
  }

  fetch('/portal/api/status', { credentials: 'same-origin' })
    .then(function (r) { return r.json(); })
    .then(function (st) {
      var link = $('#loginLink');
      if (link) {
        if (st.logged_in) {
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

      var badge = $('#navUnread');
      if (badge) {
        badge.innerHTML = st.unread > 0
          ? '<span class="badge blue">' + st.unread + '</span>'
          : '';
      }

      // 未登录时，受保护模块统一回登录页并带 next
      document.querySelectorAll('[data-auth="1"]').forEach(function (a) {
        if (st.logged_in) return;
        a.addEventListener('click', function (e) {
          e.preventDefault();
          goLogin(a.getAttribute('href'));
        });
      });
    })
    .catch(function () {});
})();
