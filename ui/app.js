/* Faultline report UI — plain script, no dependencies, no innerHTML from data.
 *
 * Reads the report from, in order:
 *   1. window.FAULTLINE_REPORT     (report.js, or the committed sample wrapped in JS)
 *   2. fetch("report.json")        (written by ./eval.sh; needs http)
 *   3. fetch("fixtures/demo-report.json")
 *   4. <script src="report.js">    (file:// fallback for the generated report)
 *   5. <script src="fixtures/demo-report.js">  (file:// fallback for the demo)
 * When all of that fails, an empty state explains how to generate a report.
 *
 * Only fields documented in docs/report-schema.md are read.
 */
(function () {
  "use strict";

  var FAULT_CLASS_ORDER = [
    "sign_flip",
    "threshold_flatten",
    "early_return",
    "boundary_off_by_one",
    "doc_metric_drift"
  ];

  /* Used only when report.fault_classes is missing: the schema fixes these five
   * ids, so the labels are not invented, just restated. */
  var FALLBACK_CLASS_TEXT = {
    sign_flip: ["Sign Flip", "A sign or absolute value flips the result."],
    threshold_flatten: ["Threshold Flatten", "A safety limit is replaced by zero or dropped."],
    early_return: ["Early Return", "A guard returns early, returns nothing, or swallows the error."],
    boundary_off_by_one: ["Off By One", "A limit is one too many or one too few."],
    doc_metric_drift: ["Claim Drift", "The README promises a number the code does not produce."]
  };

  var FALLBACK_CLASSES = FAULT_CLASS_ORDER.map(function (id) {
    var fallback = FALLBACK_CLASS_TEXT[id];
    return {
      id: id,
      label: fallback[0],
      short: fallback[1],
      description: ""
    };
  });

  var state = {
    report: null,
    source: null,
    repoId: null,
    open: null, // { rowKey, fcId }
    rowFilter: "",
    statusFilter: "all",
    matrixScrolled: false
  };

  var lastTrigger = null;

  /* ------------------------------------------------------------------ */
  /* tiny DOM helpers                                                    */
  /* ------------------------------------------------------------------ */

  function h(tag, props) {
    var node = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (key) {
        var value = props[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key.indexOf("on") === 0 && typeof value === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), value);
        } else node.setAttribute(key, value === true ? "" : String(value));
      });
    }
    for (var i = 2; i < arguments.length; i++) append(node, arguments[i]);
    return node;
  }

  function append(node, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (c) {
        append(node, c);
      });
      return;
    }
    node.appendChild(typeof child === "object" ? child : document.createTextNode(String(child)));
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  function byId(id) {
    return document.getElementById(id);
  }

  /* Safe inline formatting for README sentences: **bold** and `code` only.
   * Everything else stays literal text — never innerHTML from report data. */
  function richText(value) {
    var frag = document.createDocumentFragment();
    var text = String(value == null ? "" : value);
    text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).forEach(function (part) {
      if (!part) return;
      var bold = part.length > 4 && part.slice(0, 2) === "**" && part.slice(-2) === "**";
      var code = part.length > 2 && part.charAt(0) === "`" && part.charAt(part.length - 1) === "`";
      if (bold) frag.appendChild(h("strong", { text: part.slice(2, -2) }));
      else if (code) frag.appendChild(h("code", { class: "inline-code", text: part.slice(1, -1) }));
      else frag.appendChild(document.createTextNode(part));
    });
    return frag;
  }

  /* ------------------------------------------------------------------ */
  /* formatting                                                          */
  /* ------------------------------------------------------------------ */

  function num(value, fallback) {
    var n = typeof value === "number" ? value : parseFloat(value);
    if (!isFinite(n)) return fallback === undefined ? null : fallback;
    return n;
  }

  function int(value, fallback) {
    var n = num(value, null);
    return n === null ? fallback === undefined ? 0 : fallback : Math.round(n);
  }

  function pct(value) {
    var n = num(value, null);
    return n === null ? "—" : Math.round(n * 100) + "%";
  }

  function twoDp(value) {
    var n = num(value, null);
    return n === null ? "—" : n.toFixed(2);
  }

  function seconds(value) {
    var n = num(value, null);
    if (n === null) return "—";
    if (n >= 60) return (n / 60).toFixed(1) + " min";
    return (n < 10 ? n.toFixed(1) : Math.round(n).toString()) + "s";
  }

  function when(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    try {
      return d.toLocaleString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      });
    } catch (err) {
      return String(iso);
    }
  }

  function verdictSlug(verdict) {
    var v = String(verdict || "").toUpperCase();
    if (v === "FALSE GREEN") return "false-green";
    if (v === "MOSTLY TESTED") return "mostly-tested";
    if (v === "HARDENED") return "hardened";
    if (v === "SUITE DID NOT RUN") return "untested";
    return "neutral";
  }

  var CHIP_TEXT = {
    escaped: "ESCAPED",
    review: "NEEDS REVIEW",
    harmless: "HARMLESS",
    killed: "CAUGHT",
    real: "proven",
    equivalent: "harmless rewrite",
    unproven: "not proven",
    drift: "DRIFT",
    verified: "VERIFIED",
    unverifiable: "UNVERIFIABLE"
  };

  function statusChip(word, extraClass) {
    var key = String(word || "").toLowerCase();
    var known = Object.prototype.hasOwnProperty.call(CHIP_TEXT, key);
    var mod = known ? key : "unverifiable";
    if (mod === "survived") mod = "escaped";
    return h("span", {
      class: "status status--" + mod + (extraClass ? " " + extraClass : ""),
      text: CHIP_TEXT[mod] || String(word || "unknown")
    });
  }

  /* What the word above the fold actually means. Without this the report's loudest label is a
     term the reader has to infer from a matrix they have not scrolled to yet. */
  function verdictWhy(verdict) {
    if (verdict === "FALSE GREEN") {
      return "Green because the suite passes, false because bugs walk straight through it.";
    }
    if (verdict === "HARDENED") {
      return "This suite scores at least 95; check the matrix for any remaining escapes.";
    }
    if (verdict === "MOSTLY TESTED") {
      return "Most edits are caught; the crimson cells are the gaps.";
    }
    if (verdict === "BASELINE FAILED") return "The original tests failed before any edit. Fix them and scan again.";
    if (verdict === "INSUFFICIENT EVIDENCE") return "Too few confirmed outcomes to grade this suite.";
    if (verdict === "SUITE DID NOT RUN") {
      return "We could not execute this repo's tests, so nothing here is verified.";
    }
    return "";
  }

  function verdictChip(verdict, small) {
    var label = verdict || "UNRATED";
    return h("span", {
      class:
        "verdict verdict--" +
        verdictSlug(label) +
        (small ? " verdict--sm" : ""),
      text: label
    });
  }

  /* ------------------------------------------------------------------ */
  /* data loading                                                        */
  /* ------------------------------------------------------------------ */

  function looksLikeReport(value) {
    return !!value && typeof value === "object" && Array.isArray(value.repos);
  }

  function loadScript(src) {
    return new Promise(function (resolve) {
      var s = document.createElement("script");
      var done = false;
      s.src = src;
      s.async = false;
      s.onload = function () {
        if (done) return;
        done = true;
        resolve(true);
      };
      s.onerror = function () {
        if (done) return;
        done = true;
        resolve(false);
      };
      document.head.appendChild(s);
    });
  }

  function fetchJson(path) {
    if (typeof fetch !== "function") return Promise.resolve(null);
    if (location.protocol === "file:") return Promise.resolve(null);
    return fetch(path, { cache: "no-store" }).then(
      function (res) {
        if (!res.ok) return null;
        return res.json();
      },
      function () {
        return null;
      }
    );
  }

  function loadReport() {
    /* 1. window.FAULTLINE_REPORT — present when report.js was already included,
     *    or injected by the report.js we load below (that is the file:// path). */
    return Promise.resolve()
      .then(function () {
        if (looksLikeReport(window.FAULTLINE_REPORT)) {
          return { report: window.FAULTLINE_REPORT, source: "report.js" };
        }
        return loadScript("report.js").then(function (ok) {
          if (ok && looksLikeReport(window.FAULTLINE_REPORT)) {
            return { report: window.FAULTLINE_REPORT, source: "report.js" };
          }
          return null;
        });
      })
      /* 2. report.json — what ./eval.sh also writes, fetched when served over http. */
      .then(function (found) {
        if (found) return found;
        return fetchJson("report.json").then(function (json) {
          if (looksLikeReport(json)) return { report: json, source: "report.json" };
          return null;
        });
      })
      /* 3. the committed sample, as JSON over http… */
      .then(function (found) {
        if (found) return found;
        return fetchJson("fixtures/demo-report.json").then(function (json) {
          if (looksLikeReport(json)) {
            return { report: json, source: "fixtures/demo-report.json (bundled sample)" };
          }
          return null;
        });
      })
      /* …and as a script when the page was opened straight from disk. */
      .then(function (found) {
        if (found) return found;
        return loadScript("fixtures/demo-report.js").then(function (ok) {
          if (ok && looksLikeReport(window.FAULTLINE_REPORT)) {
            return { report: window.FAULTLINE_REPORT, source: "fixtures/demo-report.js (bundled sample)" };
          }
          return null;
        });
      });
  }

  /* ------------------------------------------------------------------ */
  /* trust score card                                                    */
  /* ------------------------------------------------------------------ */

  function suiteIsGreen(report) {
    var repos = report.repos || [];
    if (!repos.length) return null;
    var red = 0;
    var known = 0;
    repos.forEach(function (repo) {
      var code = repo && repo.suite ? num(repo.suite.exit_code, null) : null;
      if (code === null) return;
      known++;
      if (code !== 0) red++;
    });
    if (!known) return null;
    return red === 0;
  }

  function renderHero(report) {
    var host = clear(byId("hero"));
    // Start with one pull request. The corpus aggregate belongs in the Benchmark section.
    var selected = repo() || (report.repos || [])[0] || {};
    var s = selected || {};
    var counts = repoCounts(selected);
    var claims = repoClaims(selected);
    var escaped = int(s.real_escapes, 0);
    var review = int(s.needs_review, 0);
    var harmless = int(s.equivalent_escapes, 0);
    var suite = s.suite || {};
    var green = suite.exit_code === 0 && suite.tests_run > 0;

    var scoreValue = s.verdict === "INSUFFICIENT EVIDENCE" ? null : num(s.trust_score, null);
    var scoreBox = h(
      "div",
      { class: "hero__score" },
      h("p", { class: "eyebrow", text: "Trust score" }),
      h(
        "p",
        { class: "score", "aria-label": (scoreValue === null ? "no score" : scoreValue + " out of 100") },
        h("span", { class: "num", text: scoreValue === null ? "—" : String(Math.round(scoreValue)) }),
        h("span", { class: "score__max", "aria-hidden": "true", text: "/100" })
      ),
      h("p", { class: "score__grade", text: s.grade ? "Grade " + s.grade : "No grade recorded" }),
      h(
        "div",
        { class: "hero__chips" },
        verdictChip(s.verdict),
        h("p", { class: "verdict__why", text: verdictWhy(s.verdict) })
      )
    );

    // Line 2 is the argument in one sentence: the suite passes, and N bugs got through anyway.
    var headline =
      green && escaped
        ? suite.tests_run + " of " + suite.tests_run + " tests pass — and " + escaped +
          (escaped === 1 ? " planted bug got" : " planted bugs got") + " through anyway"
        : s.headline || "No headline in this report";

    var facts = h("div", { class: "facts" });
    facts.appendChild(
      h(
        "div",
        { class: "fact" + (escaped > 0 ? " fact--bad" : " fact--ok") },
        h("span", { class: "fact__value num", text: String(escaped) }),
        h("span", {
          class: "fact__label",
          text: "proven " + (escaped === 1 ? "escape" : "escapes") + " of " + counts.mutants + " edits"
        })
      )
    );
    facts.appendChild(
      h(
        "div",
        { class: "fact" + (green ? " fact--ok" : " fact--bad") },
        h("span", { class: "fact__value", text: green ? "Green" : "Red" }),
        h("span", {
          class: "fact__label",
          text: green
            ? "the suite exits 0 · " + int(counts.killed, 0) + " edits caught"
            : suite.tests_run ? "the original tests failed" : "no original tests ran"
        })
      )
    );
    facts.appendChild(
      h(
        "div",
        { class: "fact" + (claims.drift > 0 ? " fact--bad" : " fact--ok") },
        h("span", { class: "fact__value num", text: claims.drift + " of " + claims.total }),
        h("span", { class: "fact__label", text: "README claims disagree with the code" })
      )
    );
    facts.appendChild(
      h(
        "div",
        { class: "fact" },
        h("span", { class: "fact__value num", text: seconds(s.runtime_seconds) }),
        h("span", { class: "fact__label", text: "to break it " + counts.mutants + " ways and probe every survivor" })
      )
    );

    var read = h(
      "div",
      { class: "hero__read" },
      h("p", { class: "hero__kicker", text: (s.one_liner || s.title || "") + " · " + (s.kind || "") }),
      h("h1", { class: "hero__headline", text: headline }),
      s.subline ? h("p", { class: "hero__subline", text: s.subline }) : null,
      facts
    );

    host.appendChild(scoreBox);
    host.appendChild(read);

    if (review || harmless) {
      host.appendChild(
        h("p", {
          class: "hero__aside",
          text:
            (review
              ? review + (review === 1 ? " further edit stayed" : " further edits stayed") +
                " green but is not proven to matter (needs review). "
              : "") +
            (harmless
              ? harmless + (harmless === 1 ? " is a provably harmless rewrite. " : " are provably harmless rewrites. ")
              : "") +
            "Only the crimson cells are bugs."
        })
      );
    }

    // "How to read this" is a collapsible below the matrix now, not a wall above it.
  }

  /* ------------------------------------------------------------------ */
  /* repo selector                                                       */
  /* ------------------------------------------------------------------ */

  function repoById(id) {
    var repos = (state.report && state.report.repos) || [];
    for (var i = 0; i < repos.length; i++) if (repos[i].id === id) return repos[i];
    return null;
  }

  function repoCounts(repo) {
    var c = repo.counts || {};
    var failures = repo.failures || [];
    var survived = 0;
    var killed = 0;
    failures.forEach(function (f) {
      if (f.status === "survived") survived++;
      else if (f.status === "killed") killed++;
    });
    return {
      mutants: int(c.mutants, failures.length),
      killed: int(c.killed, killed),
      survived: int(c.survived, survived),
      invalid: int(c.invalid, 0)
    };
  }

  function repoClaims(repo) {
    var claims = repo.claims || [];
    var out = { total: claims.length, drift: 0, verified: 0, unverifiable: 0 };
    claims.forEach(function (c) {
      if (c.status === "drift") out.drift++;
      else if (c.status === "verified") out.verified++;
      else out.unverifiable++;
    });
    return out;
  }

  function renderRepos(report) {
    var host = clear(byId("repos"));
    var repos = report.repos || [];
    byId("repos-count").textContent =
      "Benchmark PRs (" + repos.length + ")";

    // A one-line strip, not a wall of cards: DESIGN.md wants the matrix above the fold, and the
    // repo picker is navigation, not content.
    repos.forEach(function (repo) {
      var selected = repo.id === state.repoId;
      var btn = h("button", {
        type: "button",
        class: "chip-repo chip-repo--" + (repo.kind || "weak"),
        "aria-pressed": selected ? "true" : "false",
        "data-repo": repo.id || "",
        title:
          (repo.one_liner || repo.title || "") +
          " · " + (repo.verdict || "") +
          " · " + int(repo.real_escapes, 0) + " proven · " +
          int(repo.needs_review, 0) + " need review · " +
          int(repo.equivalent_escapes, 0) + " harmless",
        onclick: function () {
          selectRepo(repo.id);
        }
      });
      btn.appendChild(
        h("span", {
          class: "chip-repo__kind",
          text: repo.kind === "hardened" ? "hardened" : "AI PR",
        })
      );
      btn.appendChild(
        h("span", { class: "chip-repo__name", text: shortTitle(repo.title || repo.id || "untitled") })
      );
      btn.appendChild(
        h("span", { class: "chip-repo__score num", text: String(int(repo.trust_score, 0)) })
      );
      host.appendChild(btn);
    });
  }

  /* The titles are long sentences ("Invoice late fees — clamp overdue charges"); a strip needs
     the domain, not the sentence. */
  function shortTitle(title) {
    var head = String(title).split("—")[0].trim();
    return head.length > 34 ? head.slice(0, 32).trim() + "…" : head;
  }

  /* The explainer that used to sit above the fold, moved behind a disclosure below the matrix,
     so the first screen is the evidence and not the tutorial. */
  function renderHowTo(repo) {
    var host = byId("howto-body");
    if (!host) return;
    host.textContent = "";
    var counts = repoCounts(repo || {});
    var escaped = int(repo && repo.real_escapes, 0);
    var copy = h("p");
    copy.appendChild(
      richText(
        "Faultline built **" + counts.mutants + "** throwaway copies of this PR, each with one small, " +
          "deliberate bug planted in it: a flipped sign, a dropped clamp, a guard that returns " +
          "nothing, a boundary moved by one. Then it ran this PR's own test suite against every " +
          "broken copy. A bug the suite fails on is **caught**. A bug the suite does not notice " +
          "**escaped**: the tests still pass and the defect ships. **" + escaped + "** proven " +
          "regressions escaped here."
      )
    );
    host.appendChild(copy);
    var glossary = h("dl", { class: "explainer__glossary" });
    [
      ["Escaped", "proven: the behaviour changed and the suite stayed green"],
      ["Needs review", "the suite stayed green, but Faultline could not prove the edit matters"],
      ["Harmless", "proven not to change behaviour, so not a bug"],
      ["Caught", "the suite failed, as it should"]
    ].forEach(function (pair) {
      glossary.appendChild(h("dt", { text: pair[0] }));
      glossary.appendChild(h("dd", { text: pair[1] }));
    });
    host.appendChild(glossary);
  }

  function renderMatrixVerdict(repo) {
    var host = byId("matrix-verdict");
    if (!host) return;
    host.textContent = "";
    var suite = (repo && repo.suite) || {};
    var escaped = int(repo && repo.real_escapes, 0);
    var review = int(repo && repo.needs_review, 0);
    var harmless = int(repo && repo.equivalent_escapes, 0);
    var green = suite.exit_code === 0;
    var tests = int(suite.tests_run, 0);
    if (!green || !tests) {
      host.className = "matrix-verdict matrix-verdict--bad";
      host.appendChild(
        h("span", {
          text: tests ? "The original suite failed. Fix the baseline before measuring test coverage." : "No tests ran on the original. Mutation results cannot be scored."
        })
      );
      return;
    }
    host.className = "matrix-verdict";
    host.appendChild(h("span", { class: "matrix-verdict__mark", "aria-hidden": "true", text: "✓" }));
    host.appendChild(
      h("span", {
        text:
          tests + "/" + tests + " tests passed on the original — the crimson cells are bugs they let through"
      })
    );
    host.appendChild(
      h("span", {
        class: "matrix-verdict__aside",
        text: escaped + " proven · " + review + " needs review · " + harmless + " harmless"
      })
    );
  }

  /* ------------------------------------------------------------------ */
  /* matrix model                                                        */
  /* ------------------------------------------------------------------ */

  /* A failure's plain-English text: `why` is the documented field; real reports
   * currently carry `description` instead, so accept both and never invent. */
  function failureWhy(failure) {
    if (!failure) return "";
    return failure.why || failure.description || "";
  }

  function faultClasses(report) {
    var classes = Array.isArray(report.fault_classes) ? report.fault_classes : [];
    var byIdMap = {};
    classes.forEach(function (c) {
      if (c && c.id) byIdMap[c.id] = c;
    });
    // Trust the report's own list; fall back to the schema order only when it is absent. This
    // is why a retired column (mock_bypass) cannot linger in the header after the tool stops
    // publishing it.
    var published = FAULT_CLASS_ORDER.filter(function (id) {
      return !classes.length || byIdMap[id];
    });
    return published.map(function (id, index) {
      return byIdMap[id] || FALLBACK_CLASSES[index];
    });
  }

  function buildRows(repo, classes) {
    var failures = (repo.failures || []).slice();
    var order = [];
    var map = {};

    failures.forEach(function (f) {
      var key = "fn::" + (f.file || "?") + "::" + (f.function || "?");
      if (!map[key]) {
        map[key] = {
          key: key,
          kind: "function",
          label: f.function || "<module>",
          sub: (f.file || "") + (num(f.line, null) !== null ? ":" + f.line : ""),
          cells: {},
          escaped: 0,
          review: 0,
          harmless: 0,
          killed: 0,
          failures: []
        };
        order.push(key);
      }
      var row = map[key];
      row.failures.push(f);
      if (num(f.line, null) !== null && row.sub.indexOf(":" + f.line) === -1) {
        row.sub = (f.file || "") + ":" + f.line;
      }
      var cls = f.fault_class && classes.some(function (c) { return c.id === f.fault_class; })
        ? f.fault_class
        : null;
      if (!cls) return;
      var cell = row.cells[cls] || (row.cells[cls] = { failures: [] });
      cell.failures.push(f);
    });

    var funcRows = order.map(function (key) {
      var row = map[key];
      Object.keys(row.cells).forEach(function (cls) {
        var cell = row.cells[cls];
        // Worst-state-wins, using the vocabulary the report publishes. The order matters:
        // a proven escape outranks a needs-review survivor, which outranks a harmless one.
        var RANK = { escaped: 3, review: 2, harmless: 1, killed: 0 };
        var worst = "killed";
        cell.failures.forEach(function (f) {
          var st = f.state || (f.status === "survived" ? "review" : "killed");
          if ((RANK[st] || 0) > (RANK[worst] || 0)) worst = st;
        });
        cell.status = worst;
        cell.state = worst;
        cell.counts = { escaped: 0, review: 0, harmless: 0, killed: 0 };
        cell.failures.forEach(function (f) {
          var st = f.state || (f.status === "survived" ? "review" : "killed");
          cell.counts[st] = (cell.counts[st] || 0) + 1;
        });
        // Sort once, here, so tab 1 is always the finding. renderDetail runs on every render and
        // re-sorting there would be undone by the next buildRows.
        var TAB_ORDER = { escaped: 0, review: 1, harmless: 2, killed: 3 };
        cell.failures = cell.failures.slice().sort(function (a, b) {
          var sa = TAB_ORDER[a.state || (a.status === "survived" ? "review" : "killed")];
          var sb = TAB_ORDER[b.state || (b.status === "survived" ? "review" : "killed")];
          return (sa === undefined ? 9 : sa) - (sb === undefined ? 9 : sb);
        });
        row.escaped += cell.counts.escaped;
        row.review += cell.counts.review;
        row.harmless += cell.counts.harmless;
        row.killed += cell.counts.killed;
      });
      row.total = row.failures.length;
      return row;
    });

    var claimRows = (repo.claims || []).map(function (claim) {
      var row = {
        key: "claim::" + (claim.claim_id || claim.text || Math.random()),
        kind: "claim",
        label: claim.kind || "claim",
        sub: claim.text || "",
        subRich: true,
        cells: {},
        escaped: 0,
        review: 0,
        harmless: 0,
        killed: 0,
        total: 1,
        claim: claim
      };
      if (claim.status === "drift" || claim.status === "verified") {
        row.cells.doc_metric_drift = {
          failure: null,
          claim: claim,
          status: claim.status === "drift" ? "escaped" : "killed",
          state: claim.status === "drift" ? "escaped" : "killed",
          count: 1
        };
        if (claim.status === "drift") row.escaped = 1;
        else row.killed = 1;
      }
      return row;
    });

    return { functions: funcRows, claims: claimRows };
  }

  function rowMatches(row) {
    // Only a proven escape counts as "escaped" for the filter; review rows are a third state.
    if (row.kind === "claim" && state.statusFilter !== "all") return false;
    if (state.statusFilter === "escaped" && row.escaped === 0) return false;
    if (state.statusFilter === "review" && row.review === 0) return false;
    if (state.statusFilter === "killed" && (row.escaped > 0 || row.review > 0 || row.total === 0)) return false;
    var q = state.rowFilter.trim().toLowerCase();
    if (!q) return true;
    var hay = (
      row.label +
      " " +
      row.sub +
      " " +
      (row.failures || [])
        .map(function (f) {
          return [f.function, f.file, f.operator, f.fault_class, failureWhy(f), f.mutant_id].join(" ");
        })
        .join(" ") +
      " " +
      (row.claim ? [row.claim.text, row.claim.claimed, row.claim.actual, row.claim.kind].join(" ") : "")
    ).toLowerCase();
    return hay.indexOf(q) !== -1;
  }

  /* ------------------------------------------------------------------ */
  /* matrix rendering                                                    */
  /* ------------------------------------------------------------------ */

  function renderBrief(repo) {
    var host = clear(byId("brief"));
    var counts = repoCounts(repo);
    var claims = repoClaims(repo);
    var repair = repo.repair || {};
    var suite = repo.suite || {};

    host.appendChild(
      h(
        "div",
        null,
        h("p", { class: "brief__label", text: "What the PR claimed" }),
        h("p", { class: "brief__story", text: repo.story || repo.one_liner || "No story recorded." })
      )
    );

    var meta = h("div", { class: "brief__meta" });
    function row(label, valueNode) {
      meta.appendChild(h("div", { class: "brief__row" }, h("span", { text: label }), h("b", null, valueNode)));
    }
    row(
      "Suite",
      h("span", {
        class: "mono-chip",
        text: String(suite.exit_code === undefined || suite.exit_code === null ? repo.test_command || "unknown" : "exit " + suite.exit_code)
      })
    );
    if (num(suite.tests_run, null) !== null) {
      row("Tests run", h("span", { class: "num", text: String(suite.tests_run) }));
    }
    row("Bugs escaped", h("span", { class: "num", text: String(counts.survived) }));
    row("Bugs killed", h("span", { class: "num", text: String(counts.killed) }));
    if (counts.invalid > 0) {
      row(
        "Invalid mutants",
        h("span", { class: "num", text: String(counts.invalid) + " (excluded)" })
      );
    }
    row(
      "Claims drifted",
      h("span", { class: "num", text: claims.drift + " of " + claims.total })
    );
    if (num(repair.projected_kill_rate, null) !== null) {
      row("Projected kill rate", h("span", { class: "num", text: pct(repair.projected_kill_rate) }));
    }
    host.appendChild(meta);
  }

  function renderMatrix() {
    var report = state.report;
    var repo = repoById(state.repoId);
    var classes = faultClasses(report);
    var head = clear(byId("matrix-head"));
    var body = clear(byId("matrix-body"));
    var caption = byId("matrix-caption");
    var detailHost = clear(byId("detail-host"));

    if (!repo) {
      byId("matrix-count").textContent = "";
      byId("toolbar-hint").textContent = "";
      clear(caption).appendChild(document.createTextNode("No repository in this report."));
      head.appendChild(h("tr", null, h("th", { scope: "col", text: "Function / claim" })));
      body.appendChild(h("tr", null, h("td", { class: "no-rows", text: "Nothing to show." })));
      return;
    }

    var rows = buildRows(repo, classes);
    var allRows = rows.functions.concat(rows.claims);
    var visible = allRows.filter(rowMatches);

    renderMatrixVerdict(repo);
    renderBrief(repo);
    renderHowTo(repo);

    var headRow = h(
      "tr",
      null,
      h("th", { scope: "col", class: "col-target", text: "Function / claim" })
    );
    classes.forEach(function (cls) {
      var th = h("th", { scope: "col", title: cls.short || cls.label || cls.id });
      th.appendChild(h("span", { class: "fc-label", text: cls.label || cls.id }));
      headRow.appendChild(th);
    });
    head.appendChild(headRow);

    var totalEscapes = rows.functions.reduce(function (acc, r) { return acc + r.escaped; }, 0);
    var totalReview = rows.functions.reduce(function (acc, r) { return acc + r.review; }, 0);
    var totalHarmless = rows.functions.reduce(function (acc, r) { return acc + r.harmless; }, 0);
    var totalKilled = rows.functions.reduce(function (acc, r) { return acc + r.killed; }, 0);

    clear(caption);
    append(caption, [
      h("b", { text: repo.title || repo.id }),
      " — ",
      String(rows.functions.length) + " functions, ",
      String(rows.claims.length) + " README claims — ",
      h("b", { text: String(totalEscapes) }),
      " proven · " + totalReview + " needs review · " + totalHarmless + " harmless · " +
        totalKilled + " caught."
    ]);

    function addGroup(labelText) {
      var tr = h("tr", { class: "matrix__group" });
      tr.appendChild(h("th", { scope: "colgroup", colspan: String(classes.length + 1), text: labelText }));
      body.appendChild(tr);
    }

    function addRow(row) {
      var tr = h("tr", { "data-row": row.key });
      var th = h("th", { scope: "row" });
      var tags = h("span", { class: "row-tags" });
      if (row.kind === "claim") tags.appendChild(h("span", { class: "row-kind", text: "README" }));
      if (row.failures && row.failures.some(function (f) { return f.mock_shadowed; })) {
        tags.appendChild(h("span", { class: "row-kind", text: "mocked" }));
      }
      if (tags.childNodes.length) th.appendChild(tags);
      th.appendChild(h("span", { class: "row-label", text: row.label }));
      var sub = h("span", { class: "row-sub" });
      if (row.subRich) sub.appendChild(richText(row.sub));
      else sub.textContent = row.sub;
      th.appendChild(sub);
      if (row.kind !== "claim") th.appendChild(
        h(
          "span",
          { class: "row-escapes" + (row.escaped > 0 ? " row-escapes--bad" : "") },
          h("b", { text: String(row.escaped) }),
          " proven",
          row.review ? h("span", { class: "row-escapes__aside", text: " · " + row.review + " review" }) : null,
          row.harmless ? h("span", { class: "row-escapes__aside", text: " · " + row.harmless + " same" }) : null,
          h("span", { class: "row-escapes__aside", text: " · " + row.killed + " caught" })
        )
      );
      tr.appendChild(th);

      classes.forEach(function (cls) {
        var td = h("td");
        var cell = row.cells[cls.id];
        if (!cell) {
          td.appendChild(h("span", { class: "mx-none", "aria-hidden": "true", text: "·" }));
          td.appendChild(h("span", { class: "visually-hidden", text: "No injected bug in " + (cls.label || cls.id) }));
          tr.appendChild(td);
          return;
        }
        var count = cell.count || (cell.failures ? cell.failures.length : 1);
        var isOpen =
          state.open && state.open.rowKey === row.key && state.open.fcId === cls.id;
        var STATE_WORD = {
          escaped: "Escaped",
          review: "Review",
          harmless: "Same",
          killed: "Caught"
        };
        var STATE_SPOKEN = {
          escaped: "escaped, a proven bug the suite did not catch",
          review: "needs review, survived but not proven to change behaviour",
          harmless: "harmless, proven not to change behaviour",
          killed: "caught by the suite"
        };
        var cellState = cell.state || cell.status;
        var btn = h("button", {
          type: "button",
          class: "mx",
          "data-status": cellState,
          "data-state": cellState,
          "data-row": row.key,
          "data-fc": cls.id,
          "aria-expanded": isOpen ? "true" : "false",
          "aria-label":
            (cls.label || cls.id) +
            ": " +
            (cell.claim ? cell.claim.status : STATE_SPOKEN[cellState] || cellState) +
            (count > 1 ? ", " + count + " edits" : "") +
            " in " + row.label +
            " — open details",
          onclick: function (event) {
            openDetail(row.key, cls.id, event.currentTarget);
          }
        });
        btn.appendChild(h("span", { text: cell.claim ? CHIP_TEXT[cell.claim.status] : STATE_WORD[cellState] || cellState }));
        if (count > 1) btn.appendChild(h("span", { class: "mx__count", text: "× " + count }));
        td.appendChild(btn);
        tr.appendChild(td);
      });

      body.appendChild(tr);
    }

    var anyVisible = false;
    var visibleFns = rows.functions.filter(rowMatches);
    var visibleClaims = rows.claims.filter(rowMatches);
    if (visibleFns.length) {
      anyVisible = true;
      addGroup("Functions under test");
      visibleFns.forEach(addRow);
    }
    if (visibleClaims.length) {
      anyVisible = true;
      addGroup("README claims");
      visibleClaims.forEach(addRow);
    }
    if (!anyVisible) {
      var nothingAtAll = allRows.length === 0;
      body.appendChild(
        h(
          "tr",
          null,
          h("td", {
            class: "no-rows",
            colspan: String(classes.length + 1),
            text: nothingAtAll
              ? "This repository has no injected bugs or README claims in the report."
              : "No rows match this filter. Clear the filter to see all " + allRows.length + " rows."
          })
        )
      );
    }

    // the matrix scrolls horizontally once the classes no longer fit
    var wrap = byId("matrix-wrap");
    var scrollHint = byId("matrix-scroll-hint");
    var overflowing = wrap.scrollWidth - wrap.clientWidth > 8;
    scrollHint.hidden = !overflowing || state.matrixScrolled;
    if (!wrap.getAttribute("data-scroll-wired")) {
      wrap.setAttribute("data-scroll-wired", "true");
      wrap.addEventListener("scroll", function () {
        if (wrap.scrollLeft > 12 && !state.matrixScrolled) {
          state.matrixScrolled = true;
          scrollHint.hidden = true;
        }
      });
    }

    var hint =
      "Showing " +
      visible.length +
      " of " +
      allRows.length +
      " rows";
    if (state.statusFilter === "killed") hint += " · only rows with nothing escaped";
    if (state.statusFilter === "escaped") hint += " · only rows with a proven escape";
    if (state.statusFilter === "review") hint += " · only rows that need review";
    byId("toolbar-hint").textContent = hint;

    var claimsDrift = repoClaims(repo).drift;
    byId("matrix-count").textContent =
      totalEscapes + " escaped bugs · " + claimsDrift + " drifted claims";

    if (state.open) renderDetail(detailHost, rows, classes);
    return rows;
  }

  /* ------------------------------------------------------------------ */
  /* detail panel                                                        */
  /* ------------------------------------------------------------------ */

  function repo() {
    return repoById(state.repoId) || {};
  }

  function tailLines(text, okPattern) {
    var out = [];
    (typeof text === "string" ? text : "").replace(/\s+$/, "").split("\n").forEach(function (line) {
      if (!line.trim()) return;
      out.push({ text: line, cls: okPattern && okPattern.test(line.trim()) ? "log__ok" : "" });
    });
    return out;
  }

  function suiteLogLines(repoObj, failure) {
    var suite = repoObj.suite || {};
    var cmd =
      suite.command ||
      repoObj.test_command ||
      "python -m unittest discover -s tests -q";
    var lines = [{ text: "$ " + cmd, cls: "log__cmd" }];

    // Preferred: the mutant run's own output, which the report may carry.
    if (failure && typeof failure.output_tail === "string" && failure.output_tail.trim()) {
      lines.push({
        text:
          "# re-run on a copy with " +
          (failure.operator || "a mutation") +
          " applied at " +
          (failure.file || "?") +
          ":" +
          (failure.line === undefined ? "?" : failure.line),
        cls: ""
      });
      lines = lines.concat(tailLines(failure.output_tail, /^OK\b/));
      if (failure.status === "survived") {
        lines.push({
          text:
            "→ exit " +
            (num(failure.exit_code, null) === null ? "0" : failure.exit_code) +
            " — the suite passed with the bug in place (" +
            (failure.proof === "equivalent"
              ? "no behavioural difference on sampled calls)"
              : "behaviour changed") +
            ")",
          cls: "log__ok"
        });
      } else {
        lines.push({
          text: "→ the suite failed against this mutant, which is the correct result",
          cls: ""
        });
      }
      return lines;
    }

    // Fallback: the repo's own green run, plus what Faultline observed.
    lines = lines.concat(tailLines(suite.output_tail, /^OK\b/));
    if (failure) {
      if (failure.status === "killed") {
        (failure.detected_by || []).forEach(function (id) {
          lines.push({ text: "this mutant was caught by: " + id, cls: "" });
        });
      } else {
        lines.push({
          text: "→ the same command exited 0 with this bug in place",
          cls: "log__ok"
        });
      }
    }
    return lines;
  }

  /* "Why it matters" is two sentences, not an operator description:
     (1) the concrete call and the two values, straight from the probe,
     (2) what the suite does about it. The operator's own description drops to a grey line. */
  function whyBlock(failure) {
    var box = h("div", { class: "detail__why" });
    box.appendChild(h("p", { class: "eyebrow", text: "Why it matters" }));
    var lines = [];
    var divergence = (failure.divergences || [])[0];
    if (divergence && divergence.args) {
      var call =
        (failure.function || "f") +
        "(" + divergence.args.map(function (a) { return JSON.stringify(a); }).join(", ") + ")";
      lines.push(
        call + " returns " + divergence.expected + " today; with this edit it returns " +
          divergence.actual + "."
      );
    } else if (failure.proof_reason) {
      lines.push(failure.proof_reason);
    }
    if (failure.state === "escaped") {
      lines.push("The suite stayed green with the edit in place, so nothing here pins this behaviour.");
    } else if (failure.state === "review") {
      lines.push("Faultline could not drive this function with concrete inputs, so it is not claiming a bug.");
    } else if (failure.state === "harmless") {
      lines.push("Every probe returned the same value, so the edit changes nothing a caller can see.");
    } else if (failure.state === "killed") {
      lines.push("The suite failed on this edit, which is the outcome you want.");
    }
    lines.forEach(function (text) {
      box.appendChild(h("p", { text: text }));
    });
    if (failure.mock_shadowed) {
      box.appendChild(
        h("p", {
          class: "detail__why-note",
          text: "This function is patched out in the repo's own tests, so an edit to it could never be seen."
        })
      );
    }
    var operatorNote = failureWhy(failure);
    if (operatorNote) {
      box.appendChild(h("p", { class: "detail__why-note", text: operatorNote }));
    }
    return box;
  }

  function diffPane(failure) {
    var pane = h("div", { class: "pane" });
    var head = h(
      "div",
      { class: "pane__head" },
      h("span", { text: "− original / + mutated" }),
      h("span", { class: "pane__badge", text: failure.operator || "mutation" })
    );
    pane.appendChild(head);
    var pre = h("pre", { class: "diff", tabindex: "0" });
    var diff = typeof failure.diff === "string" ? failure.diff : "";
    if (!diff.trim()) {
      pre.appendChild(h("span", { class: "line line--ctx", text: "(no diff recorded for this mutant)" }));
    } else {
      diff.split("\n").forEach(function (line) {
        var cls = "line--ctx";
        if (line.charAt(0) === "+") cls = "line--add";
        else if (line.charAt(0) === "-") cls = "line--del";
        pre.appendChild(h("span", { class: "line " + cls, text: line || " " }));
      });
    }
    pane.appendChild(pre);
    pane.appendChild(
      h("div", {
        class: "pane__foot",
        text:
          (failure.file || "?") +
          ":" +
          (failure.line === undefined ? "?" : failure.line) +
          " · fault class " +
          (failure.fault_class || "unknown")
      })
    );
    return pane;
  }

  function logPane(repoObj, failure) {
    var pane = h("div", { class: "pane" });
    var head = h(
      "div",
      { class: "pane__head" },
      h("span", { text: "The green suite" }),
      h("span", {
        class: "pane__badge",
        text: failure && failure.status === "killed" ? "failed, correctly" : "passed"
      })
    );
    pane.appendChild(head);
    var pre = h("pre", { class: "log", tabindex: "0" });
    suiteLogLines(repoObj, failure).forEach(function (line) {
      pre.appendChild(h("span", { class: line.cls ? line.cls : null, text: line.text }));
      pre.appendChild(document.createTextNode("\n"));
    });
    pane.appendChild(pre);
    var hasMutantLog =
      failure && typeof failure.output_tail === "string" && failure.output_tail.trim();
    var testsRun = num((repoObj.suite || {}).tests_run, null);
    pane.appendChild(
      h("div", {
        class: "pane__foot",
        text: hasMutantLog
          ? "Verbatim output of the same command run against the mutated copy."
          : "Verbatim tail of the repository's own run" +
            (testsRun === null ? "" : " of " + testsRun + " tests") +
            "; the note marks what Faultline injected."
      })
    );
    return pane;
  }

  function claimPane(claim) {
    var pane = h("div", { class: "pane" });
    pane.appendChild(
      h(
        "div",
        { class: "pane__head" },
        h("span", { text: "README promise vs code" }),
        h("span", { class: "pane__badge", text: claim.kind || "claim" })
      )
    );
    var box = h("div", { class: "claim-compare" });
    [
      ["Claimed", claim.claimed],
      ["Actual", claim.actual],
      ["Evidence", claim.evidence]
    ].forEach(function (pair) {
      if (pair[1] === undefined || pair[1] === null || pair[1] === "") return;
      box.appendChild(
        h(
          "div",
          { class: "claim-compare__row" },
          h("span", { class: "claim-compare__key", text: pair[0] }),
          h("span", { class: "claim-compare__val", text: String(pair[1]) })
        )
      );
    });
    pane.appendChild(box);
    if (claim.text) {
      var quote = h("blockquote", { class: "quote" });
      quote.appendChild(richText(claim.text));
      pane.appendChild(quote);
    }
    pane.appendChild(
      h("div", {
        class: "pane__foot",
        text: claim.status === "drift" ? "Documentation and code disagree." : "Documentation and code agree."
      })
    );
    pane.appendChild(
      h(
        "div",
        { class: "pane__head", style: "border-top:1px solid var(--rule)" },
        h("span", { text: "Check result" }),
        h("span", { class: "pane__badge", text: claim.status || "unknown" })
      )
    );
    var pre = h("pre", { class: "log", tabindex: "0" });
    var lines = [
      { text: "$ faultline claims --repo " + (state.repoId || ""), cls: "log__cmd" },
      {
        text: "# sentence: " + (claim.text || ""),
        cls: ""
      },
      { text: "claimed: " + (claim.claimed || "—"), cls: "" },
      { text: "actual : " + (claim.actual || "—"), cls: "" },
      { text: "evidence: " + (claim.evidence || "—"), cls: "" },
      {
        text:
          "→ " +
          (claim.status === "drift"
            ? "drift — the code does not produce the documented value"
            : claim.status === "verified"
            ? "verified — the code produces the documented value"
            : "unverifiable — no code path or execution could confirm it"),
        cls: claim.status === "drift" ? "" : "log__ok"
      }
    ];
    lines.forEach(function (line) {
      pre.appendChild(h("span", { class: line.cls || null, text: line.text }));
      pre.appendChild(document.createTextNode("\n"));
    });
    pane.appendChild(pre);
    return pane;
  }

  function renderDetail(host, rows, classes) {
    var open = state.open;
    if (!open) return;
    var repoObj = repo();
    var all = rows.functions.concat(rows.claims);
    var row = null;
    for (var i = 0; i < all.length; i++) if (all[i].key === open.rowKey) row = all[i];
    if (!row) return;
    var cell = row.cells[open.fcId];
    if (!cell) return;

    var cls = null;
    for (var j = 0; j < classes.length; j++) if (classes[j].id === open.fcId) cls = classes[j];

    // Tabs are pre-sorted in buildRows: proven escape, needs-review, harmless, caught.

    var panel = h("section", {
      class: "detail",
      id: "detail",
      tabindex: "-1",
      "aria-label": "Details for " + row.label + " · " + ((cls && cls.label) || open.fcId)
    });

    var headBox = h("div", { class: "detail__head" });
    var titleWrap = h("div", { style: "min-width:0;flex:1 1 240px" });
    titleWrap.appendChild(
      h(
        "p",
        { class: "eyebrow" },
        (cls ? cls.label : open.fcId) +
          " · " +
          (row.kind === "claim" ? "README claim" : "function under test")
      )
    );
    titleWrap.appendChild(
      h(
        "h3",
        { class: "detail__title" },
        h("code", { text: row.label }),
        row.kind === "function" ? h("span", { class: "row-sub", text: row.sub }) : null
      )
    );
    var meta = h("div", { class: "detail__meta" });
    if (cell.failures) {
      var survivedHere = cell.failures.filter(function (f) { return f.status === "survived"; });
      var provenHere = cell.failures.filter(function (f) { return f.state === "escaped"; });
      var reviewHere = cell.failures.filter(function (f) { return f.state === "review"; });
      meta.appendChild(statusChip(cell.state));
      if (cell.failures.length > 1) {
        meta.appendChild(
          h("span", {
            class: "tag",
            text:
              cell.failures.length +
              " injected bugs in this cell" +
              (provenHere.length ? " · " + provenHere.length + " proven escapes" : "")
          })
        );
      }
      // how many of the escapes are proven behavioural changes, if the report says
      var proofs = { real: 0, equivalent: 0, unproven: 0 };
      survivedHere.forEach(function (f) {
        if (proofs[f.proof] !== undefined) proofs[f.proof]++;
      });
      if (proofs.real) meta.appendChild(statusChip("real"));
      if (proofs.equivalent) meta.appendChild(statusChip("equivalent"));
      if (proofs.unproven) meta.appendChild(statusChip("unproven"));
      if (cell.failures.some(function (f) { return f.mock_shadowed; })) {
        meta.appendChild(h("span", { class: "tag", text: "function mocked in tests" }));
      }
    } else if (cell.claim) {
      meta.appendChild(statusChip(cell.claim.status));
      if (cell.claim.kind) meta.appendChild(h("span", { class: "tag", text: cell.claim.kind }));
    }
    titleWrap.appendChild(meta);
    headBox.appendChild(titleWrap);
    var closeBtn = h(
      "button",
      {
        type: "button",
        class: "detail__close",
        onclick: function () {
          closeDetail();
        }
      },
      "Close",
      h("span", { "aria-hidden": "true", text: "✕" })
    );
    headBox.appendChild(closeBtn);
    panel.appendChild(headBox);

    // selector chips when a cell holds several bugs
    var current = state.open.item || 0;
    if (cell.failures && cell.failures.length > 1) {
      var items = h("div", { class: "detail__items", role: "group", "aria-label": "Bugs in this cell" });
      cell.failures.forEach(function (f, idx) {
        items.appendChild(
          h("button", {
            type: "button",
            class: "item-chip",
            "aria-pressed": idx === current ? "true" : "false",
            text:
              idx + 1 + " · " + (f.operator || "mutation") +
              " (" + ((f.state_label || (f.status === "survived" ? "ESCAPED" : "CAUGHT")).toLowerCase()) + ")",
            onclick: function () {
              state.open.item = idx;
              renderMatrix();
              var again = byId("detail");
              if (again) again.focus({ preventScroll: true });
            }
          })
        );
      });
      panel.appendChild(items);
    }

    var body = h("div", { class: "detail__body" });

    if (cell.claim) {
      body.appendChild(claimPane(cell.claim));
      body.appendChild(
        h(
          "div",
          { class: "detail__why" },
          h("p", { class: "eyebrow", text: "Why it matters" }),
          h("p", { text: cell.claim.why || "No explanation recorded for this claim." })
        )
      );
    } else {
      var failure = cell.failures[Math.min(current, cell.failures.length - 1)];
      var split = h("div", { class: "detail__split" });
      split.appendChild(diffPane(failure));
      split.appendChild(logPane(repoObj, failure));
      body.appendChild(split);
      body.appendChild(whyBlock(failure));
      var ct = failure.countertest;
      if (ct && ct.snippet) {
        var wrap = h("div", { class: "snippet-wrap" });
        wrap.appendChild(
          h(
            "div",
            { class: "pane__head" },
            h("span", { text: "Test that pins today's behaviour" }),
            h("span", {
              class: "pane__badge",
              text: ct.verified
                ? "green on original · red on broken copy · " + int(ct.cases, 0) + " cases"
                : "not verified"
            })
          )
        );
        // Collapsed to the first assertion so the green-log/broken-line pair stays the focus
        // Full source is one click away, never hidden.
        // Skip the module docstring and the import preamble: what a reader wants to see first is
        // the call and the assertion it pins, not the licence header.
        var snippetLines = String(ct.snippet).split("\n");
        var firstAssert = -1;
        for (var li = 0; li < snippetLines.length; li++) {
          if (/^\s*self\.assert/.test(snippetLines[li])) {
            firstAssert = li;
            break;
          }
        }
        var start = 0;
        if (firstAssert > 0) {
          for (var lj = firstAssert; lj >= 0; lj--) {
            if (/^\s*def\s+test_/.test(snippetLines[lj])) {
              start = lj;
              break;
            }
          }
          // keep the class line too
          for (var lk = start; lk >= 0; lk--) {
            if (/^class\s+/.test(snippetLines[lk])) {
              start = lk;
              break;
            }
          }
        }
        var head =
          firstAssert >= 0
            ? snippetLines.slice(start, firstAssert + 2).join("\n")
            : snippetLines.slice(0, 12).join("\n");
        var pre = h("pre", { tabindex: "0" });
        pre.textContent = head + "\n\n# … " + int(ct.cases, 0) + " pinned calls; show all to see the rest";
        var full = h("pre", { tabindex: "0", hidden: "" });
        full.textContent = ct.snippet;
        var toggle = h("button", {
          type: "button",
          class: "snippet-toggle",
          text: "show all " + int(ct.cases, 0) + " cases",
          onclick: function (event) {
            var open = full.hasAttribute("hidden");
            if (open) full.removeAttribute("hidden");
            else full.setAttribute("hidden", "");
            event.currentTarget.textContent = open
              ? "hide extra cases"
              : "show all " + int(ct.cases, 0) + " cases";
          }
        });
        wrap.appendChild(pre);
        wrap.appendChild(full);
        wrap.appendChild(toggle);
        wrap.appendChild(
          h("div", {
            class: "pane__foot",
            text:
              "Characterization test — it records what the code does today. Confirm that is what " +
              "you intended before merging." +
              (ct.test_name ? " (" + ct.test_name + ")" : "")
          })
        );
        body.appendChild(wrap);
      } else if (ct && ct.verified === false) {
        body.appendChild(
          h("p", {
            class: "detail__why",
            style: "display:block;color:var(--ink-mute);font-size:12.5px",
            text: "No counter-test could be verified for this bug, so Faultline reports it without a fix."
          })
        );
      }
    }

    panel.appendChild(body);

    var foot = h("div", { class: "detail__foot" });
    foot.appendChild(h("span", { text: "Press Esc to close" }));
    if (cell.failures && cell.failures[0] && cell.failures[0].mutant_id) {
      foot.appendChild(h("span", { class: "mono-chip", text: cell.failures[0].mutant_id }));
    }
    panel.appendChild(foot);

    host.appendChild(panel);
  }

  function openDetail(rowKey, fcId, trigger) {
    var same =
      state.open && state.open.rowKey === rowKey && state.open.fcId === fcId;
    if (same) {
      closeDetail();
      return;
    }
    // `item: 0` is deliberate: renderDetail sorts the cell so index 0 is the proven escape when
    // the cell holds one, so clicking a crimson cell never lands on a caught mutant.
    state.open = { rowKey: rowKey, fcId: fcId, item: 0 };
    lastTrigger = trigger || null;
    updateHash();
    renderMatrix();
    var panel = byId("detail");
    if (panel) {
      panel.focus({ preventScroll: true });
      if (typeof panel.scrollIntoView === "function") {
        panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
  }

  function closeDetail() {
    if (!state.open) return;
    updateHash();
    var rowKey = state.open.rowKey;
    var fcId = state.open.fcId;
    state.open = null;
    renderMatrix();
    // the cell button was rebuilt by renderMatrix, so re-query it for focus
    var target = null;
    var cells = document.querySelectorAll("button.mx");
    for (var i = 0; i < cells.length; i++) {
      if (
        cells[i].getAttribute("data-row") === rowKey &&
        cells[i].getAttribute("data-fc") === fcId
      ) {
        target = cells[i];
        break;
      }
    }
    if (!target && lastTrigger && document.contains(lastTrigger)) target = lastTrigger;
    if (target) target.focus({ preventScroll: true });
  }

  /* ------------------------------------------------------------------ */
  /* claim drift table                                                   */
  /* ------------------------------------------------------------------ */

  function renderClaims() {
    var repoObj = repo();
    var body = clear(byId("claims-body"));
    var claims = (repoObj && repoObj.claims) || [];
    var drift = 0;
    claims.forEach(function (c) {
      if (c.status === "drift") drift++;
    });
    byId("claims-count").textContent =
      claims.length === 0
        ? "no claims found"
        : drift + " drifted of " + claims.length + " checked";

    if (!claims.length) {
      body.appendChild(
        h("tr", null, h("td", { class: "empty-row", colspan: "5", text: "No README claims were extracted for this repository." }))
      );
      return;
    }

    claims.forEach(function (claim) {
      var tr = h("tr");
      var textTd = h("td", { "data-label": "README sentence" });
      var textEl = h("span", { class: "claims__text" });
      textEl.appendChild(richText(claim.text || ""));
      textTd.appendChild(textEl);
      if (claim.why) textTd.appendChild(h("span", { class: "claims__why" }, richText(claim.why)));
      if (claim.kind) textTd.appendChild(h("span", { class: "claims__kind", text: claim.kind }));
      tr.appendChild(textTd);

      var statusTd = h("td", { "data-label": "Status" });
      statusTd.appendChild(
        h("span", {
          class: "status status--" + (claim.status || "unverifiable"),
          text: claim.status || "unverifiable"
        })
      );
      tr.appendChild(statusTd);

      /* Every cell goes through richText: the README sentences contain `**bold**` and `` `code` ``,
         and printing them raw put literal asterisks and backticks in the table. */
      [
        ["Claimed", "claims__val", claim.claimed],
        ["Actual in code", "claims__val", claim.actual],
        ["Evidence", "claims__evidence", claim.evidence],
      ].forEach(function (cell) {
        var td = h("td", { "data-label": cell[0] });
        var span = h("span", { class: cell[1] });
        span.appendChild(richText(cell[2] || "—"));
        td.appendChild(span);
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
  }

  /* ------------------------------------------------------------------ */
  /* benchmark strip                                                     */
  /* ------------------------------------------------------------------ */

  function renderBench() {
    var report = state.report;
    var section = byId("bench-section");
    var metrics = report.metrics;
    if (!metrics || typeof metrics !== "object") {
      section.hidden = true;
      return;
    }
    var host = clear(byId("bench"));
    section.hidden = false;

    // Whatever the report publishes as `metrics.metrics` is what gets rendered, in that order.
    // The definitions come from the report too (scripts/merge_metrics.py), so the UI cannot
    // describe a metric differently from the script that computed it.
    var keys =
      Array.isArray(metrics.metrics) && metrics.metrics.length
        ? metrics.metrics
        : Object.keys(metrics).filter(function (key) {
            return /^(escape_|claim_|verdict_|runtime_)/.test(key);
          });

    var LABELS = {
      escape_precision: "Escape precision",
      escape_recall: "Escape recall",
      claim_drift_precision: "Claim precision",
      claim_drift_recall: "Claim recall",
      verdict_accuracy: "Verdict accuracy",
      runtime_seconds: "Runtime"
    };

    // The pair a non-expert reads first: the same feature, badly tested and well tested.
    var corpus = metrics.corpus || {};
    if (corpus.weak && corpus.hardened) {
      var pair = h("div", { class: "bench__pair" });
      [
        ["worst benchmark PR", corpus.weak],
        ["best hardened PR", corpus.hardened]
      ].forEach(function (entry, index) {
        if (index === 1) pair.appendChild(h("span", { class: "bench__pair-vs", "aria-hidden": "true", text: "↔" }));
        pair.appendChild(
          h(
            "div",
            { class: "bench__pair-card bench__pair-card--" + (index === 0 ? "weak" : "hardened") },
            h("p", { class: "bench__pair-kicker", text: entry[0] }),
            h("p", { class: "bench__pair-score num" }, String(entry[1].trust_score || 0)),
            h("p", { class: "bench__pair-verdict", text: entry[1].verdict || "" }),
            h("p", { class: "bench__pair-title", text: entry[1].title || entry[1].id || "" })
          )
        );
      });
      if (typeof corpus.gap === "number") {
        pair.appendChild(
          h("span", {
            class: "bench__gap",
            text: "every hardened fixture scores at least " + corpus.gap + " points above every weak one"
          })
        );
      }
      host.appendChild(
        h(
          "div",
          { class: "bench__head" },
          h("p", { class: "eyebrow", text: "Across " + (report.repos || []).length + " benchmark PRs" }),
          h("p", {
            class: "bench__note",
            text: "Do stronger tests earn a higher score? Compare the weakest original and the highest-scoring hardened fixture. The tiles below explain how each benchmark measure is calculated."
          })
        )
      );
      host.appendChild(pair);
    }

    var grid = h("div", { class: "bench__grid" });
    var shown = 0;

    keys.forEach(function (key) {
      var value = metrics[key];
      if (value === undefined || value === null) return;
      var numeric = num(value, null);
      if (numeric === null) return;
      shown++;
      var isRuntime = key === "runtime_seconds";
      var definition = (metrics.definitions && metrics.definitions[key]) || "";
      var label = LABELS[key] || key.replace(/_/g, " ");
      var btn = h("button", {
        type: "button",
        class: "metric",
        "aria-expanded": "false",
        title: definition,
        onclick: function (event) {
          var el = event.currentTarget;
          el.setAttribute("aria-expanded", el.getAttribute("aria-expanded") === "true" ? "false" : "true");
        }
      });
      var valueEl = h("span", { class: "metric__value num" });
      valueEl.appendChild(document.createTextNode(isRuntime ? twoDp(numeric) + "s" : twoDp(numeric)));
      valueEl.appendChild(h("small", { text: isRuntime ? "seconds" : "0–1" }));
      btn.appendChild(valueEl);
      btn.appendChild(h("span", { class: "metric__label", text: label }));
      btn.appendChild(h("span", { class: "metric__def", text: definition }));
      grid.appendChild(btn);
    });

    if (shown) {
      host.appendChild(
        h(
          "div",
          { class: "bench__head" },
          h("p", { class: "eyebrow", text: "How accurate is the tool on this corpus" }),
          h("p", {
            class: "bench__note",
            text: "Precision answers “when Faultline flags something, is it right?”. Recall answers “does it find everything?”. Select a tile for the exact definition."
          })
        )
      );
      host.appendChild(grid);
    }
    byId("bench-count").textContent = shown + (shown === 1 ? " metric" : " metrics");
  }

  /* ------------------------------------------------------------------ */
  /* legend                                                              */
  /* ------------------------------------------------------------------ */

  function renderLegend() {
    var host = clear(byId("legend"));
    faultClasses(state.report).forEach(function (cls, index) {
      var item = h("div", { class: "legend__item" });
      item.appendChild(h("span", { class: "legend__idx", text: String(index + 1).padStart(2, "0") }));
      var box = h("div");
      box.appendChild(h("p", { class: "legend__label", text: cls.label || cls.id }));
      box.appendChild(h("p", { class: "legend__id", text: cls.id }));
      if (cls.short) box.appendChild(h("p", { class: "legend__short", text: cls.short }));
      if (cls.description) box.appendChild(h("p", { class: "legend__desc", text: cls.description }));
      item.appendChild(box);
      host.appendChild(item);
    });
  }

  /* ------------------------------------------------------------------ */
  /* selection + boot                                                    */
  /* ------------------------------------------------------------------ */

  function selectRepo(id) {
    state.repoId = id;
    state.open = null;
    updateHash();
    renderRepos(state.report);
    renderMatrix();
    renderClaims();
  }

  function renderReport(report, source) {
    state.report = report;
    var repos = report.repos || [];
    var preferred = null;
    for (var i = 0; i < repos.length; i++) {
      if (repos[i].verdict === "FALSE GREEN") {
        preferred = repos[i];
        break;
      }
    }
    state.repoId = (preferred || repos[0] || {}).id || null;

    // A finding is linkable: #billing-fees/is_past_due/boolean_flip opens that PR and that cell.
    var link = parseHash();
    if (link && link.repoId) {
      var known = false;
      for (var k = 0; k < repos.length; k++) if (repos[k].id === link.repoId) known = true;
      if (known) {
        state.repoId = link.repoId;
        pendingDeepLink = link;
      }
    }

    var generated = report.generated_at;
    var gen = report.generator || {};
    var sourceTag = byId("source-tag");
    sourceTag.hidden = false;
    sourceTag.textContent = "source: " + source;
    var genTag = byId("generated-tag");
    if (generated) {
      genTag.hidden = false;
      genTag.textContent = "generated " + when(generated);
    }
    byId("foot-meta").textContent =
      (gen.name || "Faultline") +
      (gen.version ? " v" + gen.version : "") +
      (report.schema ? " · " + report.schema : "") +
      (gen.python ? " · python " + gen.python : "");

    byId("boot").hidden = true;
    byId("report").hidden = false;

    renderHero(report);
    renderRepos(report);
    renderMatrix();
    renderClaims();
    renderBench();
    renderLegend();
    applyDeepLink();
  }

  /* --- deep links ----------------------------------------------------- */

  var pendingDeepLink = null;

  function parseHash() {
    var raw = (location.hash || "").replace(/^#/, "");
    if (!raw) return null;
    var parts = raw.split("/").map(function (part) {
      try {
        return decodeURIComponent(part);
      } catch (error) {
        return part;
      }
    });
    if (!parts[0]) return null;
    return { repoId: parts[0], rowLabel: parts[1] || null, faultClass: parts[2] || null };
  }

  function applyDeepLink() {
    var link = pendingDeepLink || parseHash();
    if (!link || !link.rowLabel) return;
    pendingDeepLink = null;
    // Rows are keyed by file+function, but a link should read like the PR: match on the label.
    var rows = buildRows(repo(), faultClasses(state.report));
    var all = rows.functions.concat(rows.claims);
    var target = null;
    for (var i = 0; i < all.length; i++) {
      if (all[i].label === link.rowLabel) {
        target = all[i];
        break;
      }
    }
    if (!target) return;
    var fcId = link.faultClass;
    if (!fcId || !target.cells[fcId]) {
      fcId = null;
      // fall back to the cell that holds the most interesting finding in that row
      Object.keys(target.cells).forEach(function (key) {
        if (!fcId) fcId = key;
        else if (target.cells[key].escaped && !target.cells[fcId].escaped) fcId = key;
      });
    }
    if (!fcId) return;
    state.open = { rowKey: target.key, fcId: fcId, item: 0 };
    renderMatrix();
    var panel = byId("detail");
    if (panel && panel.scrollIntoView) panel.scrollIntoView({ block: "center", behavior: "auto" });
  }

  function updateHash() {
    if (!state.repoId) return;
    var next = "#" + state.repoId;
    if (state.open) {
      var rows = buildRows(repo(), faultClasses(state.report));
      var all = rows.functions.concat(rows.claims);
      for (var i = 0; i < all.length; i++) {
        if (all[i].key === state.open.rowKey) {
          next += "/" + all[i].label + "/" + state.open.fcId;
          break;
        }
      }
    }
    if (location.hash !== next) {
      try {
        history.replaceState(null, "", next);
      } catch (error) {
        location.hash = next;
      }
    }
  }

  function renderEmpty() {
    byId("boot").hidden = true;
    byId("empty").hidden = false;
  }

  function wireToolbar() {
    var filter = byId("row-filter");
    filter.addEventListener("input", function () {
      state.rowFilter = filter.value || "";
      state.open = null;
      renderMatrix();
    });
    var group = byId("status-filter");
    group.addEventListener("click", function (event) {
      var btn = event.target.closest ? event.target.closest("button[data-status]") : null;
      if (!btn) return;
      state.statusFilter = btn.getAttribute("data-status");
      Array.prototype.forEach.call(group.querySelectorAll("button"), function (b) {
        b.setAttribute("aria-pressed", b === btn ? "true" : "false");
      });
      state.open = null;
      renderMatrix();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && state.open) {
        event.preventDefault();
        closeDetail();
      }
    });
  }

  function boot() {
    wireToolbar();
    window.addEventListener("hashchange", function () {
      var link = parseHash();
      if (!link) return;
      if (link.repoId && link.repoId !== state.repoId) {
        state.repoId = link.repoId;
        state.open = null;
        renderHero(state.report);
        renderRepos(state.report);
        renderMatrix();
        renderClaims();
      }
      pendingDeepLink = link;
      applyDeepLink();
    });
    loadReport().then(
      function (found) {
        if (found) renderReport(found.report, found.source);
        else renderEmpty();
      },
      function () {
        renderEmpty();
      }
    );
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
