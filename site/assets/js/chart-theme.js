// OilRadar report theme for Chart.js: white page, black ink, one purple accent.
(function () {
  if (typeof Chart === 'undefined') return;
  var INK = '#000', FAINT = '#767676', GRID = '#e3e3e3';
  var d = Chart.defaults;
  d.font.family = "'Archivo', sans-serif";
  d.font.size = 12;
  d.color = FAINT;
  d.borderColor = GRID;
  d.elements.line.borderWidth = 2;
  d.elements.line.borderJoinStyle = 'round';
  d.elements.line.borderCapStyle = 'round';
  d.elements.point.radius = 0;
  d.elements.point.hoverRadius = 4;
  d.elements.bar.borderWidth = 0;
  d.scale.grid.color = GRID;
  d.scale.grid.tickColor = INK;
  d.scale.border = Object.assign({}, d.scale.border, { color: INK, dash: [] });
  var tt = d.plugins.tooltip;
  tt.backgroundColor = '#fff';
  tt.titleColor = INK;
  tt.bodyColor = '#1d1d1d';
  tt.footerColor = FAINT;
  tt.borderColor = INK;
  tt.borderWidth = 1;
  tt.cornerRadius = 0;
  tt.padding = 8;
  tt.titleFont = { family: "'Archivo', sans-serif", weight: '700', size: 12 };
  tt.bodyFont = { family: "'Archivo', sans-serif", size: 12 };
  var lg = d.plugins.legend.labels;
  lg.boxWidth = 10; lg.boxHeight = 10; lg.color = '#3a3a3a';

  // Series colours follow the report: black, greys, one purple accent.
  var MAP = {
    '196,38,46': '0,0,0',        // red  -> ink
    '180,83,9': '118,118,118',    // amber -> grey
    '31,122,63': '122,47,242'     // green -> accent
  };
  var HEXMAP = { '#c4262e': '#000000', '#b45309': '#767676', '#1f7a3f': '#7a2ff2' };
  function remap(c) {
    if (typeof c !== 'string') return c;
    var lc = c.toLowerCase();
    if (HEXMAP[lc]) return HEXMAP[lc];
    var m = lc.match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(,\s*[0-9.]+\s*)?\)$/);
    if (m) { var k = m[1] + ',' + m[2] + ',' + m[3]; if (MAP[k]) return 'rgba(' + MAP[k] + (m[4] || ',1') + ')'; }
    return c;
  }
  function remapVal(v) {
    if (Array.isArray(v)) return v.map(remap);
    if (typeof v === 'function') return function () { return remapVal(v.apply(this, arguments)); };
    return remap(v);
  }
  var KEYS = ['borderColor', 'backgroundColor', 'pointBackgroundColor', 'pointBorderColor',
              'hoverBackgroundColor', 'hoverBorderColor'];
  Chart.register({
    id: 'oilradarPalette',
    beforeUpdate: function (chart) {
      (chart.data.datasets || []).forEach(function (ds) {
        if (ds.__orPal) return; ds.__orPal = true;
        KEYS.forEach(function (k) { if (ds[k] !== undefined) ds[k] = remapVal(ds[k]); });
      });
    }
  });

  // Report charts have no area fills under a single line.
  Chart.register({
    id: 'oilradarNoAreaFill',
    beforeUpdate: function (chart) {
      (chart.data.datasets || []).forEach(function (ds) {
        if ((chart.config.type === 'line' || ds.type === 'line') &&
            (ds.fill === true || ds.fill === 'origin' || ds.fill === 'start')) ds.fill = false;
        if ((chart.config.type === 'line' || ds.type === 'line') && (ds.data || []).length > 12 &&
            typeof ds.pointRadius === 'number' && ds.pointRadius > 0 && ds.pointRadius < 4) ds.pointRadius = 0;
      });
    }
  });

  // Report axes: straight segments, no grid on the category axis, dotted value grid.
  Chart.register({
    id: 'oilradarAxes',
    beforeInit: function (chart) {
      var t = chart.config.type;
      if (t !== 'line' && t !== 'bar') return;
      (chart.data.datasets || []).forEach(function (ds) { if (ds.tension) ds.tension = 0; });
      var o = chart.config.options || (chart.config.options = {});
      o.scales = o.scales || {};
      var sc = o.scales;
      if (!Object.keys(sc).length) { sc.x = {}; sc.y = {}; }
      var horiz = o.indexAxis === 'y';
      var lgo = o.plugins && o.plugins.legend && o.plugins.legend.labels;
      if (lgo && lgo.font && typeof lgo.font !== 'function' && lgo.font.size < 12) lgo.font = Object.assign({}, lgo.font, { size: 12 });
      Object.keys(sc).forEach(function (id) {
        var s = sc[id]; if (!s || s.display === false || s.type === 'radialLinear') return;
        var axis = s.axis || id.charAt(0);
        var isCat = horiz ? axis === 'y' : axis === 'x';
        // Readable tick labels: never below 12px
        s.ticks = s.ticks || {};
        if (typeof s.ticks.font !== 'function') {
          s.ticks.font = Object.assign({}, s.ticks.font);
          if (!s.ticks.font.size || s.ticks.font.size < 12) s.ticks.font.size = 12;
        }
        s.grid = s.grid || {};
        if (isCat) { s.grid.display = false; s.border = Object.assign({}, s.border, { display: true, color: INK, width: 1 }); }
        else if (s.grid.display !== false) { s.grid.color = GRID; s.border = Object.assign({}, s.border, { display: false, dash: [2, 3] }); }
      });
    }
  });

  // Report signature: a dot at the last point of every line series.
  Chart.register({
    id: 'oilradarEndDot',
    afterDatasetsDraw: function (chart) {
      var ctx = chart.ctx;
      chart.data.datasets.forEach(function (ds, i) {
        var meta = chart.getDatasetMeta(i);
        if (meta.type !== 'line' || meta.hidden || !chart.isDatasetVisible(i)) return;
        if (ds.fill && ds.fill !== false) return;
        var pts = meta.data || [];
        for (var k = pts.length - 1; k >= 0; k--) {
          var p = pts[k], v = ds.data[k];
          var val = (v && typeof v === 'object') ? v.y : v;
          if (val === null || val === undefined || isNaN(p.x) || isNaN(p.y)) continue;
          var col = typeof ds.borderColor === 'string' ? ds.borderColor : INK;
          ctx.save(); ctx.beginPath(); ctx.arc(p.x, p.y, 3, 0, Math.PI * 2);
          ctx.fillStyle = col; ctx.fill(); ctx.restore();
          break;
        }
      });
    }
  });
})();
