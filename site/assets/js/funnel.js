/* OilRadar funnel events for GA4 (G-TZQ5VH3GPY). Load after the gtag snippet.
 *
 *   page_view             sent by gtag('config') on every page
 *   view_pricing          the [data-pricing] block reaches the upper two thirds of the screen, once per page view
 *   click_request_access  click on any [data-tier] element; params tier, price (USD a year), placement
 *   submit_email          sent by the access form once the server took the request (ORfunnel.send)
 *
 * tier, price and placement show up in GA reports only after they are registered
 * as event-scoped custom dimensions (Admin → Custom definitions).
 */
(function () {
  function send(name, params) {
    if (typeof window.gtag === 'function') window.gtag('event', name, params || {});
  }
  window.ORfunnel = { send: send };

  var pricing = document.querySelector('[data-pricing]');
  if (pricing) {
    var seen = false;
    var fire = function () { if (!seen) { seen = true; send('view_pricing'); } };
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) { if (e.isIntersecting) { fire(); io.disconnect(); } });
      }, { rootMargin: '0px 0px -33% 0px' });
      io.observe(pricing);
    }
    document.querySelectorAll('a[href="#pricing"]').forEach(function (a) { a.addEventListener('click', fire); });
  }

  document.addEventListener('click', function (e) {
    var el = e.target.closest && e.target.closest('[data-tier]');
    if (!el) return;
    send('click_request_access', {
      tier: el.getAttribute('data-tier'),
      price: Number(el.getAttribute('data-price')) || 0,
      placement: el.getAttribute('data-placement') || 'pricing'
    });
  });
})();
