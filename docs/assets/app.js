/* AIAudit page. Rendering only: all logic lives in engine.js and data/eu_ai_act.json. */
(function () {
  'use strict';

  var E = window.AIAudit;
  var rules, model, answers, evidence = {};
  var $ = function (id) { return document.getElementById(id); };

  var GATES = [
    { n: '01', name: 'Scope', title: 'You and the system', ids: ['role', 'eu_nexus', 'exclusions'] },
    { n: '02', name: 'Prohibited practices', title: 'Prohibited practices', ids: ['prohibited'] },
    { n: '03', name: 'High-risk', title: 'High-risk uses', ids: ['annex_i', 'annex_iii', 'profiling', 'exemption', 'public_or_credit'] },
    { n: '04', name: 'Transparency', title: 'Transparency', ids: ['transparency'] },
    { n: '05', name: 'General-purpose AI', title: 'General-purpose models', ids: ['gpai'] }
  ];

  var PRESETS = [
    { label: 'CV screening tool', a: { annex_iii: ['employment'], profiling: true } },
    { label: 'Support chatbot', a: { transparency: ['interacts', 'generates'] } },
    { label: 'Spam filter', a: {} },
    { label: 'Emotion tracking at work', a: { prohibited: ['emotion_work_school'], annex_iii: ['employment'] } },
    { label: 'Bank using a credit model', a: { role: 'deployer', annex_iii: ['essential_services'], profiling: true, public_or_credit: true } },
    { label: 'Document sorter for a court', a: { annex_iii: ['justice_democracy'], exemption: ['narrow_procedural'] } },
    { label: 'Foundation model', a: { gpai: 'yes', transparency: ['generates'] } }
  ];

  var GROUPS = [
    ['prohibited', 'Stop'],
    ['high_risk', 'High-risk requirements'],
    ['transparency', 'Transparency'],
    ['gpai', 'General-purpose model'],
    ['general', 'Applies to every provider and deployer'],
    ['voluntary', 'Voluntary']
  ];

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function fmtDate(iso) {
    var d = new Date(iso + 'T00:00:00Z');
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  }
  function today() { return new Date().toISOString().slice(0, 10); }
  function fresh() { return JSON.parse(JSON.stringify(E.DEFAULT_ANSWERS)); }

  /* ---------- form ---------- */

  function question(id) { return rules.questions.find(function (q) { return q.id === id; }); }

  function fieldHtml(q) {
    var h = '<fieldset class="q" data-q="' + q.id + '"><legend>' + esc(q.prompt) + '</legend>';
    if (q.help) h += '<p class="help">' + esc(q.help) + '</p>';
    if (q.type === 'bool') {
      h += '<div class="seg">' + [['true', 'Yes'], ['false', 'No']].map(function (o) {
        return '<label><input type="radio" name="' + q.id + '" value="' + o[0] + '"><span>' + o[1] + '</span></label>';
      }).join('') + '</div>';
    } else {
      var kind = q.type === 'single' ? 'radio' : 'checkbox';
      h += '<div class="opts ' + (q.type === 'single' ? 'opts-row' : '') + '">' + q.options.map(function (o) {
        return '<label class="opt"><input type="' + kind + '" name="' + q.id + '" value="' + o.id + '">' +
          '<span class="opt-body"><span class="opt-label">' + esc(o.label) + '</span>' +
          (o.help ? '<span class="opt-help">' + esc(o.help) + '</span>' : '') +
          (o.note ? '<span class="opt-help">' + esc(o.note) + '</span>' : '') + '</span>' +
          (o.article ? '<span class="cite">' + esc(o.article.replace(', added by Regulation (EU) 2026/1744', ' · 2026')) + '</span>' : '') +
          '</label>';
      }).join('') + '</div>';
    }
    return h + '</fieldset>';
  }

  function buildForm() {
    $('form').innerHTML = GATES.map(function (g) {
      return '<section class="gate" data-gate="' + g.name + '"><header><span class="gate-n">' + g.n + '</span><h3>' + g.title + '</h3></header>' +
        g.ids.map(function (id) { return fieldHtml(question(id)); }).join('') + '</section>';
    }).join('');
    $('form').addEventListener('change', onChange);
  }

  function onChange(ev) {
    var t = ev.target, q = question(t.name);
    if (!q) return;
    if (q.type === 'bool') answers[q.id] = t.value === 'true';
    else if (q.type === 'single') answers[q.id] = t.value;
    else {
      var set = answers[q.id].filter(function (v) { return v !== t.value; });
      if (t.checked) set.push(t.value);
      answers[q.id] = set;
    }
    markPreset(null);
    render();
  }

  function syncInputs() {
    rules.questions.forEach(function (q) {
      document.querySelectorAll('[name="' + q.id + '"]').forEach(function (el) {
        var v = answers[q.id];
        el.checked = q.type === 'bool' ? String(v) === el.value
          : q.type === 'single' ? v === el.value : v.indexOf(el.value) !== -1;
      });
    });
  }

  /* answers the engine should see: hidden questions fall back to their defaults */
  function effective() {
    var a = JSON.parse(JSON.stringify(answers));
    if (!a.annex_iii.length) { a.profiling = false; a.exemption = []; }
    var deployer = a.role === 'deployer' || a.role === 'both';
    if (!deployer) a.public_or_credit = false;
    return a;
  }

  function setVisible(id, on) {
    var el = document.querySelector('[data-q="' + id + '"]');
    if (el) el.hidden = !on;
  }

  /* ---------- verdict ---------- */

  function renderVerdict(r) {
    var byGate = {};
    r.trail.forEach(function (s) { (byGate[s.step] = byGate[s.step] || []).push(s); });
    var stopAt = r.tier === 'out_of_scope' ? 'Scope' : r.tier === 'prohibited' ? 'Prohibited practices' : null;

    var rail = GATES.map(function (g) {
      var steps = byGate[g.name];
      var state = !steps ? 'skipped' : g.name === stopAt ? 'stop' : steps.some(function (s) { return s.hit; }) ? 'hit' : 'clear';
      var body = steps ? steps.map(function (s) {
        return '<li>' + esc(s.finding) + ' <span class="cite">' + esc(s.article.replace(', added by Regulation (EU) 2026/1744', '')) + '</span></li>';
      }).join('') : '<li class="muted">' + (stopAt ? 'Not reached.' : 'Not applicable.') + '</li>';
      return '<li class="stop-' + state + '"><span class="dot" aria-hidden="true"></span><div><p class="rail-name">' + g.name + '</p><ul>' + body + '</ul></div></li>';
    }).join('');

    $('verdict').className = 'verdict tier-' + r.tier;
    $('verdict').innerHTML =
      '<p class="verdict-kicker">On these answers</p>' +
      '<p class="verdict-tier">' + esc(r.label) + '</p>' +
      '<p class="verdict-sum">' + esc(r.summary) + '</p>' +
      (r.gpai ? '<p class="verdict-also">Plus obligations as a provider of a general-purpose model.</p>' : '') +
      '<ol class="rail">' + rail + '</ol>' +
      '<a class="jump" href="#duties">See what follows</a>';

    var dock = $('dock');
    dock.hidden = false;
    dock.className = 'dock tier-' + r.tier;
    dock.textContent = r.label;
  }

  /* ---------- obligations ---------- */

  function renderObligations(r) {
    var ready = E.readiness(r.obligations, evidence);
    $('readiness').innerHTML = ready.total ? (
      '<div class="ready"><div class="ready-num"><strong>' + ready.score + '%</strong><span>evidence in place</span></div>' +
      '<div class="ready-bar"><span style="width:' + ready.score + '%"></span></div>' +
      '<p>' + ready.done + ' of ' + ready.total + ' in place, ' + ready.partial + ' partial, ' + ready.missing + ' missing. Mark each requirement below as you go.</p></div>'
    ) : '';

    if (!r.obligations.length) {
      $('obligations').innerHTML = '<p class="empty">Nothing in the Act applies on these answers. If the facts change, for example the system goes on the EU market, run it again.</p>';
      return;
    }

    $('obligations').innerHTML = GROUPS.map(function (g) {
      var items = r.obligations.filter(function (o) { return o.group === g[0]; });
      if (!items.length) return '';
      return '<div class="ob-group"><h3>' + g[1] + '</h3><ul class="obs">' + items.map(function (o) {
        var when = o.applies_from
          ? (o.in_force ? '<span class="chip chip-now">Applies now</span>' : '<span class="chip chip-later">From ' + fmtDate(o.applies_from) + '</span>')
          : (o.optional ? '<span class="chip">Optional</span>' : '');
        var who = o.yours ? '' : '<span class="chip chip-other">Falls on the ' + o.owner + '</span>';
        var ev = (o.evidence && o.yours) ? '<div class="seg seg-sm" role="group" aria-label="Evidence for ' + esc(o.title) + '">' +
          [['done', 'In place'], ['partial', 'Partial'], ['missing', 'Missing']].map(function (s) {
            var on = (evidence[o.id] || 'missing') === s[0];
            return '<label><input type="radio" name="ev-' + o.id + '" value="' + s[0] + '"' + (on ? ' checked' : '') + '><span>' + s[1] + '</span></label>';
          }).join('') + '</div>' : '';
        return '<li class="ob' + (o.yours ? '' : ' ob-other') + '"><div class="ob-main"><p class="ob-title">' + esc(o.title) +
          ' <span class="cite">' + esc(o.article) + '</span></p><p class="ob-sum">' + esc(o.summary) + '</p></div>' +
          '<div class="ob-side">' + when + who + ev + '</div></li>';
      }).join('') + '</ul></div>';
    }).join('');
  }

  function summaryText(r) {
    var lines = ['AIAudit screening result (' + fmtDate(r.as_of) + ')', '', 'Category: ' + r.label, r.summary, '', 'Why:'];
    r.trail.forEach(function (s) { lines.push('- ' + s.step + ': ' + s.finding + ' [' + s.article + ']'); });
    lines.push('', 'What follows:');
    r.obligations.forEach(function (o) {
      var when = o.applies_from ? (o.in_force ? 'applies now' : 'from ' + fmtDate(o.applies_from)) : 'optional';
      lines.push('- ' + o.title + ' [' + o.article + '], ' + when + (o.yours ? '' : ', falls on the ' + o.owner));
    });
    lines.push('', 'Screening aid only. Not legal advice. ' + location.href.split('#')[0]);
    return lines.join('\n');
  }

  var last;
  function render() {
    var a = effective();
    last = E.classify(rules, a, today());
    setVisible('profiling', a.annex_iii.length > 0);
    setVisible('exemption', a.annex_iii.length > 0 && !a.profiling);
    setVisible('public_or_credit', last.tier === 'high_risk' && (a.role === 'deployer' || a.role === 'both'));
    renderVerdict(last);
    renderObligations(last);
  }

  /* ---------- presets ---------- */

  function markPreset(i) {
    document.querySelectorAll('#presets button').forEach(function (b, j) { b.setAttribute('aria-pressed', String(i === j)); });
  }
  function buildPresets() {
    $('presets').innerHTML = PRESETS.map(function (p) { return '<button type="button" class="chip-btn" aria-pressed="false">' + p.label + '</button>'; }).join('');
    $('presets').addEventListener('click', function (ev) {
      var b = ev.target.closest('button');
      if (!b) return;
      var i = Array.prototype.indexOf.call($('presets').children, b);
      answers = Object.assign(fresh(), JSON.parse(JSON.stringify(PRESETS[i].a)));
      evidence = {};
      syncInputs(); markPreset(i); render();
    });
    $('reset').addEventListener('click', function () {
      answers = fresh(); evidence = {}; syncInputs(); markPreset(null); render();
    });
  }

  /* ---------- document check ---------- */

  function renderDoc() {
    var text = $('doc').value.trim();
    var out = $('doc-result');
    if (!model) { out.innerHTML = '<p class="muted">Loading the model.</p>'; return; }
    if (text.split(/\s+/).length < 40) {
      out.innerHTML = '<p class="doc-wait">Paste at least a few paragraphs, or load a sample, to get a reading.</p>';
      return;
    }
    var s = E.scoreText(model, text, 7);
    var pct = Math.round(s.p_gap * 100);
    var band = s.p_gap >= 0.6 ? ['gap', 'Likely shows a gap'] : s.p_gap <= 0.4 ? ['ok', 'No gap flagged'] : ['mid', 'Too close to call'];
    function terms(list) {
      return list.length ? list.map(function (t) { return '<li>' + esc(t.term) + '</li>'; }).join('') : '<li class="muted">none</li>';
    }
    out.innerHTML =
      '<p class="verdict-kicker">Reading</p>' +
      '<p class="doc-band doc-' + band[0] + '">' + band[1] + '</p>' +
      '<div class="meter" role="img" aria-label="Gap likelihood ' + pct + ' percent"><span style="left:' + pct + '%"></span></div>' +
      '<div class="meter-scale"><span>No gap</span><strong>' + pct + '% gap likelihood</strong><span>Gap</span></div>' +
      '<div class="terms"><div><h4>Wording that pushed towards a gap</h4><ul>' + terms(s.towards_gap) + '</ul></div>' +
      '<div><h4>Wording that pushed the other way</h4><ul>' + terms(s.towards_compliant) + '</ul></div></div>' +
      '<p class="fineprint">' + s.tokens.toLocaleString() + ' terms read, ' + s.matched_terms.toLocaleString() + ' known terms matched. "Not" is dropped before scoring, so "does incorporate" in the lists usually means "does not incorporate".</p>';
  }

  function buildDoc(samples) {
    $('samples').innerHTML = samples.samples.map(function (s) { return '<button type="button" class="chip-btn">' + esc(s.label) + '</button>'; }).join('');
    $('samples').addEventListener('click', function (ev) {
      var b = ev.target.closest('button');
      if (!b) return;
      var s = samples.samples[Array.prototype.indexOf.call($('samples').children, b)];
      $('doc').value = s.text;
      $('sample-credit').innerHTML = esc(s.system) + '. Sample from <a href="' + samples.source_url + '">AIReg-Bench</a>, CC BY 4.0, not used in training.';
      renderDoc();
    });
    var timer;
    $('doc').addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(renderDoc, 200); $('sample-credit').textContent = ''; });
    renderDoc();
  }

  /* ---------- static sections ---------- */

  function buildStatic(metrics) {
    $('reviewed').textContent = '· reviewed ' + fmtDate(rules.meta.reviewed);
    var now = today(), placed = false;
    $('timeline-list').innerHTML = rules.timeline.map(function (t) {
      var past = t.date <= now, marker = '';
      if (!past && !placed) { placed = true; marker = '<li class="tl-today"><span>Today</span></li>'; }
      return marker + '<li class="' + (past ? 'tl-past' : 'tl-next') + '"><time datetime="' + t.date + '">' + fmtDate(t.date) + '</time><p>' + esc(t.label) + '</p></li>';
    }).join('');
    $('penalties').innerHTML = rules.penalties.map(function (p) {
      return '<div><dt>' + esc(p.breach) + ' <span class="cite">' + esc(p.article) + '</span></dt><dd>' + esc(p.cap.replace('EUR', '€')) + '</dd></div>';
    }).join('');
    $('sources').innerHTML = rules.meta.sources.map(function (s) { return '<li><a href="' + s.url + '">' + esc(s.label) + '</a></li>'; }).join('') +
      '<li><a href="https://arxiv.org/abs/2510.01474">AIReg-Bench: Benchmarking Language Models That Assess AI Regulation Compliance</a></li>';
    if (metrics) {
      var pc = function (x) { return Math.round(x * 100) + '%'; };
      $('model-facts').textContent = 'A TF-IDF and logistic regression model trained on ' + metrics.n_documents +
        ' excerpts scored by legal experts in AIReg-Bench. Tested by holding out every excerpt about one kind of system at a time, it agrees with the experts ' +
        pc(metrics.accuracy) + ' of the time. Always answering "gap" would score ' + pc(metrics.majority_baseline_accuracy) + '.' +
        (metrics.unscored_excerpts ? ' On ' + metrics.unscored_excerpts.n_documents + ' further excerpts the experts did not score, it matches the intended variant ' +
          pc(metrics.unscored_excerpts.agreement_with_intended_variant) + ' of the time.' : '');
    }
  }

  /* ---------- start ---------- */

  function get(path) { return fetch(path).then(function (r) { if (!r.ok) throw new Error(path); return r.json(); }); }

  get('data/eu_ai_act.json').then(function (r) {
    rules = r; answers = fresh();
    buildForm(); buildPresets(); syncInputs(); render();
    $('obligations').addEventListener('change', function (ev) {
      if (ev.target.name && ev.target.name.indexOf('ev-') === 0) {
        evidence[ev.target.name.slice(3)] = ev.target.value;
        renderObligations(last);
      }
    });
    $('copy').addEventListener('click', function () {
      var btn = $('copy');
      navigator.clipboard.writeText(summaryText(last)).then(
        function () { btn.textContent = 'Copied'; },
        function () { btn.textContent = 'Copy failed'; }
      ).then(function () { setTimeout(function () { btn.textContent = 'Copy summary'; }, 1600); });
    });
    return get('data/metrics.json').catch(function () { return null; });
  }).then(function (metrics) {
    buildStatic(metrics);
    return Promise.all([get('data/model.json'), get('data/samples.json')]);
  }).then(function (res) {
    model = res[0]; buildDoc(res[1]);
  }).catch(function (err) {
    $('verdict').innerHTML = '<p class="verdict-sum">Could not load the page data (' + esc(err.message) + '). Reload to try again.</p>';
  });
})();
