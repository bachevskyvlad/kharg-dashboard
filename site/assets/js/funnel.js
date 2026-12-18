/* OilRadar funnel events for GA4 (G-TZQ5VH3GPY). Load after the gtag snippet.
 *
 * Every event below shows up by name in GA → Reports → Engagement → Events with no GA setup.
 *
 *   page_view              sent by gtag('config') on every page
 *   view_pricing           the [data-pricing] block reaches the upper two thirds of the screen, once per page view
 *
 *   click_request_access   any [data-tier] button; params tier, price (USD a month), placement, button
 *   <data-event>           the same click under the button's own name, so each button is its own event.
 *                          Landing page oilradar.io (desktop and phone):
 *               click_hero_trial        "Start 7-day free trial" under the intro text
 *               click_hero_individual   "get the payment link" next to it
 *               click_table_trial       pricing table "Start free trial"
 *               click_table_individual  pricing table "Get the payment link"
 *               click_table_pro         pricing table "Request access"
 *               click_mobile_trial / click_mobile_individual / click_mobile_pro   the same three under the table on phones
 *               click_table_enterprise  "talk to us" for firms (Calendly)
 *
 *   submit_email           the access form was accepted by the server (request reached Telegram); params tier, price, button, role
 *   submit_trial           the same, per plan: trial $0,
 *   submit_individual        Individual $150 a month,
 *   submit_pro               Pro $1,500 a month
 *
 * Params (tier, price, placement, button, role) appear in reports only after they are registered
 * as event-scoped custom dimensions (Admin → Custom definitions); the event names need nothing.
 */
(function () {
  function send(name, params) {
    if (typeof window.gtag === 'function') window.gtag('event', name, params || {});
  }
  function submit(tier, price, extra) {
    var p = Object.assign({ tier: tier, price: price }, extra || {});
    if (price) { p.value = price; p.currency = 'USD'; }
    send('submit_email', p);
    send('submit_' + tier, p);
  }
  window.ORfunnel = { send: send, submit: submit };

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
    var tier = el.getAttribute('data-tier');
    var placement = el.getAttribute('data-placement') || 'pricing';
    var button = el.getAttribute('data-event') || ('click_' + placement + '_' + tier);
    var p = { tier: tier, price: Number(el.getAttribute('data-price')) || 0, placement: placement, button: button };
    send('click_request_access', p);
    send(button, p);
  });
})();
