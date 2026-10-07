/* AI RADAR Latvija — Chart.js tēma no CSS žetoniem (--viz-*, --ink-2, --font-num).
   window.ChartsTheme = { apply(), colors(), register(chart, recolor), unregister(chart) } */
(function () {
  "use strict";
  const charts = new Map();
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

  function colors() {
    return {
      v1: css("--viz-1"), v2: css("--viz-2"), v3: css("--viz-3"), grid: css("--viz-grid"), axis: css("--viz-axis"),
      ink: css("--ink"), ink2: css("--ink-2"), s1: css("--s1"), line: css("--line-strong"),
    };
  }

  function apply() {
    if (!window.Chart) return;
    const c = colors();
    const D = Chart.defaults;
    D.font.family = css("--font-num") || "Sofia Sans Condensed, sans-serif";
    D.font.size = 13;
    D.color = c.axis;
    D.borderColor = c.grid;
    D.animation = false;
    D.maintainAspectRatio = false;
    D.plugins.legend.labels.usePointStyle = true;
    D.plugins.legend.labels.color = c.ink2;
    D.plugins.tooltip.backgroundColor = c.s1;
    D.plugins.tooltip.titleColor = c.ink;
    D.plugins.tooltip.bodyColor = c.ink;
    D.plugins.tooltip.borderColor = c.line;
    D.plugins.tooltip.borderWidth = 1;
    D.plugins.tooltip.cornerRadius = 4;
    D.plugins.tooltip.usePointStyle = true;
    if (D.scale) { D.scale.grid = D.scale.grid || {}; D.scale.grid.color = c.grid; D.scale.ticks = D.scale.ticks || {}; D.scale.ticks.color = c.axis; }
  }

  function restyle() {
    apply();
    const c = colors();
    charts.forEach((recolor, ch) => {
      try {
        Object.values(ch.options.scales || {}).forEach((s) => {
          if (s.grid) s.grid.color = c.grid;
          if (s.ticks) s.ticks.color = c.axis;
          if (s.title) s.title.color = c.axis;
        });
        if (ch.options.plugins && ch.options.plugins.legend && ch.options.plugins.legend.labels) ch.options.plugins.legend.labels.color = c.ink2;
        if (recolor) recolor(ch, c);
        ch.update("none");
      } catch (e) { /* diagramma jau iznīcināta */ }
    });
  }

  function register(chart, recolor) { charts.set(chart, recolor || null); return chart; }
  function unregister(chart) { charts.delete(chart); }

  try { matchMedia("(prefers-color-scheme: dark)").addEventListener("change", restyle); } catch (e) { /* vecs pārlūks */ }
  new MutationObserver(restyle).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  apply();
  window.ChartsTheme = { apply, colors, register, unregister, restyle };
})();
