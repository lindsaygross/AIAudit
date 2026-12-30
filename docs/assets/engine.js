/*
 * AIAudit engine. Runs in the browser and in Node.
 *
 * classify() and readiness() mirror src/scoring/act_classifier.py line for
 * line, and both read rules/eu_ai_act.json. scoreText() mirrors
 * src/models/json_model.py. tests/ checks the two implementations agree.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AIAudit = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var DEFAULT_ANSWERS = {
    role: 'provider', eu_nexus: true, exclusions: [], prohibited: [],
    annex_i: false, annex_iii: [], profiling: false, exemption: [],
    transparency: [], gpai: 'no', public_or_credit: false
  };

  function options(rules, id) {
    var q = rules.questions.find(function (x) { return x.id === id; });
    var map = {};
    (q.options || []).forEach(function (o) { map[o.id] = o; });
    return map;
  }

  function classify(rules, answers, today) {
    var a = Object.assign({}, DEFAULT_ANSWERS, answers || {});
    today = today || new Date().toISOString().slice(0, 10);
    var dates = rules.dates;
    var isProvider = a.role === 'provider' || a.role === 'both';
    var isDeployer = a.role === 'deployer' || a.role === 'both';
    var trail = [];
    var obligations = [];

    function step(name, finding, article, hit) {
      trail.push({ step: name, finding: finding, article: article, hit: hit });
    }
    function add(items, group, owner, defaultDate) {
      items.forEach(function (item) {
        var from = item.date ? dates[item.date] : defaultDate;
        obligations.push({
          id: item.id, title: item.title, article: item.article, summary: item.summary,
          group: group, owner: owner,
          yours: owner === 'all' || (owner === 'provider' && isProvider) || (owner === 'deployer' && isDeployer),
          applies_from: from,
          in_force: from !== null && from <= today,
          evidence: !!item.evidence, optional: !!item.optional
        });
      });
    }
    function result(tier) {
      return {
        tier: tier, label: rules.tiers[tier].label, summary: rules.tiers[tier].summary,
        role: a.role, gpai: a.gpai !== 'no' && tier !== 'out_of_scope',
        trail: trail, obligations: obligations, as_of: today
      };
    }

    // 1. Scope
    var exclusions = options(rules, 'exclusions');
    if (!a.eu_nexus) {
      step('Scope', 'No link to the EU market or to people in the EU.', 'Art. 2(1)', true);
      return result('out_of_scope');
    }
    if (a.exclusions.length) {
      a.exclusions.forEach(function (k) {
        step('Scope', 'Excluded: ' + exclusions[k].label + '.', exclusions[k].article, true);
      });
      return result('out_of_scope');
    }
    step('Scope', "The system is within the Act's territorial and material scope.", 'Art. 2', false);

    add(rules.obligations.all, 'general', 'all', null);

    function addGpai() {
      if (a.gpai === 'no') return;
      add(rules.obligations.gpai, 'gpai', 'provider', dates.gpai);
      if (a.gpai === 'systemic') {
        add(rules.obligations.gpai_systemic, 'gpai', 'provider', dates.gpai);
        step('General-purpose AI', 'Provider of a general-purpose model with systemic risk.', 'Art. 51 and 55', true);
      } else {
        step('General-purpose AI', 'Provider of a general-purpose model.', 'Art. 53', true);
      }
    }

    // 2. Prohibited practices
    var prohibited = options(rules, 'prohibited');
    if (a.prohibited.length) {
      a.prohibited.forEach(function (k) {
        step('Prohibited practices', prohibited[k].label + '.', prohibited[k].article, true);
      });
      add(rules.obligations.prohibited, 'prohibited', 'all', dates.prohibited);
      addGpai();
      return result('prohibited');
    }
    step('Prohibited practices', 'None of the Article 5 practices apply.', 'Art. 5', false);

    // 3. High-risk
    var areas = options(rules, 'annex_iii');
    var exemptions = options(rules, 'exemption');
    var viaAnnexI = a.annex_i, viaAnnexIII = false, exempt = false;

    if (viaAnnexI) {
      step('High-risk', 'Safety component of, or itself, a product under Annex I legislation that needs third-party conformity assessment.', 'Art. 6(1)', true);
    }
    if (a.annex_iii.length) {
      a.annex_iii.forEach(function (k) {
        step('High-risk', 'Intended for use in an Annex III area: ' + areas[k].label + '.', areas[k].article, true);
      });
      if (a.profiling) {
        viaAnnexIII = true;
        step('High-risk', 'The system profiles natural persons, so the Article 6(3) exemption is not available.', 'Art. 6(3)', true);
      } else if (a.exemption.length) {
        exempt = true;
        a.exemption.forEach(function (k) {
          step('High-risk', 'Exemption claimed: ' + exemptions[k].label.toLowerCase() + '.', exemptions[k].article, false);
        });
      } else {
        viaAnnexIII = true;
        step('High-risk', 'No Article 6(3) exemption applies.', 'Art. 6(2)', true);
      }
    }
    if (!viaAnnexI && !a.annex_iii.length) {
      step('High-risk', 'Not covered by Annex I or Annex III.', 'Art. 6', false);
    }

    var highRisk = viaAnnexI || viaAnnexIII;
    if (highRisk) {
      var hrDate = viaAnnexIII ? dates.high_risk_annex_iii : dates.high_risk_annex_i;
      if (isProvider) add(rules.obligations.provider_high_risk, 'high_risk', 'provider', hrDate);
      if (isDeployer) {
        add(rules.obligations.deployer_high_risk, 'high_risk', 'deployer', hrDate);
        if (a.public_or_credit) add(rules.obligations.deployer_fria, 'high_risk', 'deployer', hrDate);
      }
    } else if (exempt && isProvider) {
      add(rules.obligations.exempt_annex_iii, 'high_risk', 'provider', dates.high_risk_annex_iii);
    }

    // 4. Transparency
    var triggers = options(rules, 'transparency');
    a.transparency.forEach(function (k) {
      var item = rules.obligations.transparency[k];
      step('Transparency', triggers[k].label + '.', triggers[k].article, true);
      add([item], 'transparency', item.role, dates.transparency);
    });
    if (!a.transparency.length) step('Transparency', 'No Article 50 trigger applies.', 'Art. 50', false);

    addGpai();

    if (highRisk) return result('high_risk');
    if (a.transparency.length) return result('transparency');

    add(rules.obligations.minimal, 'voluntary', 'all', null);
    return result('minimal');
  }

  function readiness(obligations, status) {
    var points = { done: 1, partial: 0.5, missing: 0 };
    var items = obligations.filter(function (o) { return o.evidence && o.yours; });
    if (!items.length) return { score: null, total: 0, done: 0, partial: 0, missing: 0, gaps: [] };
    var states = items.map(function (o) { return (status || {})[o.id] || 'missing'; });
    var sum = states.reduce(function (t, s) { return t + points[s]; }, 0);
    function count(v) { return states.filter(function (s) { return s === v; }).length; }
    return {
      score: Math.round(100 * sum / items.length), total: items.length,
      done: count('done'), partial: count('partial'), missing: count('missing'),
      gaps: items.filter(function (o, i) { return states[i] !== 'done'; }).map(function (o) { return o.id; })
    };
  }

  /* ---- documentation model: TF-IDF + logistic regression ---- */

  function prepareModel(model) {
    if (model._index) return model;
    model._index = new Map(model.terms.map(function (t, i) { return [t, i]; }));
    model._stop = new Set(model.stop_words);
    return model;
  }

  function scoreText(model, text, topN) {
    prepareModel(model);
    var tokens = (String(text).toLowerCase().match(/[\p{L}\p{N}_]{2,}/gu) || [])
      .filter(function (t) { return !model._stop.has(t); });
    var counts = new Map();
    function bump(term) {
      var i = model._index.get(term);
      if (i !== undefined) counts.set(i, (counts.get(i) || 0) + 1);
    }
    var maxN = model.ngram_range[1];
    for (var n = model.ngram_range[0]; n <= maxN; n++) {
      for (var j = 0; j + n <= tokens.length; j++) bump(tokens.slice(j, j + n).join(' '));
    }
    var weights = [], norm = 0;
    counts.forEach(function (c, i) {
      var tf = model.sublinear_tf ? 1 + Math.log(c) : c;
      var w = tf * model.idf[i];
      weights.push([i, w]);
      norm += w * w;
    });
    norm = Math.sqrt(norm) || 1;
    var z = model.intercept, parts = [];
    weights.forEach(function (p) {
      var contribution = (p[1] / norm) * model.coef[p[0]];
      z += contribution;
      parts.push({ term: model.terms[p[0]], weight: contribution });
    });
    // coef points at classes[1] ("low": no gap flagged). Gap probability is the complement.
    var pPositive = 1 / (1 + Math.exp(-z));
    var pGap = model.positive_class === 'low' ? 1 - pPositive : pPositive;
    var sign = model.positive_class === 'low' ? -1 : 1;
    parts.forEach(function (p) { p.weight *= sign; });   // positive now means "towards a gap"
    parts.sort(function (x, y) { return y.weight - x.weight; });
    var k = topN || 8;
    return {
      p_gap: pGap,
      matched_terms: weights.length,
      tokens: tokens.length,
      towards_gap: parts.slice(0, k).filter(function (p) { return p.weight > 0; }),
      towards_compliant: parts.slice(-k).reverse().filter(function (p) { return p.weight < 0; })
    };
  }

  return { classify: classify, readiness: readiness, scoreText: scoreText, DEFAULT_ANSWERS: DEFAULT_ANSWERS };
});
