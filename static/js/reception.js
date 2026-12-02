/* ============================================================
   Reception page — patient lookup, test search, billing math
   ============================================================ */
(function () {
  'use strict';

  const root = document.getElementById('recPage');
  if (!root) return;

  const CURRENCY = root.dataset.currency || '';

  const state = {
    selectedPatient: null,
    selectedTests: [],
    highlightIndex: -1,
  };

  // Which discount field the user last typed into: 'percent' | 'amount'
  let _discountKind = 'percent';

  const $lookupPhone = document.getElementById('lookupPhone');
  const $lookupResults = document.getElementById('lookupResults');
  const $selectedPatientBox = document.getElementById('selectedPatientBox');
  const $spName = document.getElementById('spName');
  const $spMeta = document.getElementById('spMeta');
  const $btnChangePatient = document.getElementById('btnChangePatient');
  const $patientIdInput = document.getElementById('patientIdInput');
  const $patientBadge = document.getElementById('patientBadge');
  const $newPatientForm = document.getElementById('newPatientForm');

  const $testSearch = document.getElementById('testSearch');
  // ===== Children tooltip cache =====
  var __childrenCache = {};
  function __fetchChildren(testId) {
    if (__childrenCache[testId]) return Promise.resolve(__childrenCache[testId]);
    return fetch('/orders/api/test-children/' + testId)
      .then(function(r){ return r.json(); })
      .then(function(data){
        __childrenCache[testId] = data;
        return data;
      })
      .catch(function(){ return {children: []}; });
  }
  window.__fetchChildren = __fetchChildren;

  const $testSearchResults = document.getElementById('testSearchResults');
  const $selectedTestsList = document.getElementById('selectedTestsList');
  const $testCountBadge = document.getElementById('testCountBadge');
  const $clearTestSearch = document.getElementById('clearTestSearch');

  const $sumSubtotal = document.getElementById('sumSubtotal');
  const $sumDiscount = document.getElementById('sumDiscount');
  const $sumTotal = document.getElementById('sumTotal');
  const $sumBalance = document.getElementById('sumBalance');
  const $discountRow = document.getElementById('discountRow');
  const $discountAmount = document.getElementById('discountAmountInput');
  const $discountPercent = document.getElementById('discountPercentInput');
  const $paymentAmount = document.getElementById('paymentAmount');
  const $fillFullAmount = document.getElementById('fillFullAmount');
  const $submitBtn = document.getElementById('submitBtn');
  const $orderForm = document.getElementById('orderForm');

  // Referral typeahead
  const $referralInput = document.getElementById('referralInput');
  const $referralId = document.getElementById('referralId');
  const $referralResults = document.getElementById('referralResults');

  // Laboratory typeahead
  const $laboratoryInput = document.getElementById('laboratoryInput');
  const $laboratoryResults = document.getElementById('laboratoryResults');
  const $laboratoryId = document.getElementById('laboratoryId');

  // Age inputs
  const $ageValue = document.getElementById('ageValue');
  const $ageUnit = document.getElementById('ageUnit');
  const $ageHidden = document.getElementById('fld_patient_age');

  // ---------- helpers ----------
  function roundMoney(n) { return Math.round((Number(n) || 0)); }
  function fmt(n) { return CURRENCY + ' ' + (Number(n) || 0).toFixed(2); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function debounce(fn, delay) {
    let t;
    return function (...args) {
      clearTimeout(t);
      t = setTimeout(() => fn.apply(this, args), delay);
    };
  }
  function hideLookup() {
    if ($lookupResults) $lookupResults.style.display = 'none';
  }
  function esc(s) {
    if (s == null) return '';
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // ---------- Age → stored years ----------
  function updateAgeHidden() {
    if (!$ageHidden) return;
    const v = parseInt($ageValue?.value || 0) || 0;
    const unit = $ageUnit?.value || 'years';

    let years = 0;
    if (unit === 'years') years = v;
    else if (unit === 'months') years = v / 12.0;
    else if (unit === 'days') years = v / 365.0;

    $ageHidden.value = years ? years.toFixed(2) : '';
  }
  [$ageValue, $ageUnit].forEach(el => {
    if (el) el.addEventListener('input', updateAgeHidden);
    if (el) el.addEventListener('change', updateAgeHidden);
  });
  updateAgeHidden();

  /* ======================== PATIENT LOOKUP ======================== */
  if ($lookupPhone) {
    const doLookup = debounce(async function () {
      const phone = $lookupPhone.value.trim();
      if (phone.length < 3) { hideLookup(); return; }
      try {
        const resp = await fetch('/orders/api/patient-lookup?phone=' + encodeURIComponent(phone));
        const data = await resp.json();
        if (!Array.isArray(data) || data.length === 0) {
          $lookupResults.innerHTML =
            '<div class="lookup-empty">' +
            '<i class="bi bi-person-plus fs-5 d-block mb-1"></i>' +
            'No existing patient found.</div>';
          $lookupResults.style.display = 'block';
          return;
        }
        $lookupResults.innerHTML = '';
        data.forEach(p => {
          const div = document.createElement('div');
          div.className = 'lookup-result';
          div.innerHTML =
            '<div class="lr-name">' + esc(p.full_name) + '</div>' +
            '<div class="lr-meta">' +
            '<code>' + esc(p.patient_code) + '</code>' +
            (p.age ? ' · ' + p.age + 'y' : '') +
            (p.gender ? ' · ' + esc(p.gender) : '') +
            '</div>';
          div.addEventListener('click', () => selectPatient(p));
          $lookupResults.appendChild(div);
        });
        $lookupResults.style.display = 'block';
      } catch (err) { console.error('[lookup]', err); }
    }, 300);
    $lookupPhone.addEventListener('input', doLookup);
    $lookupPhone.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') hideLookup();
    });
  }

  document.addEventListener('click', (e) => {
    if (!$lookupResults || !$lookupPhone) return;
    if ($lookupPhone.disabled) return;
    const inWrap = $lookupPhone.parentElement.contains(e.target);
    const inDropdown = $lookupResults.contains(e.target);
    if (!inWrap && !inDropdown) hideLookup();
  });

  document.querySelectorAll('#newPatientForm input, #newPatientForm select, #newPatientForm textarea').forEach(el => {
    if (el === $lookupPhone) return;
    el.addEventListener('focus', hideLookup);
  });

  const _requiredSnapshot = new Map();
  function disablePatientFields() {
    if (!$newPatientForm) return;
    $newPatientForm.querySelectorAll('input, select, textarea').forEach(el => {
      if (!_requiredSnapshot.has(el)) _requiredSnapshot.set(el, el.required);
      el.required = false;
      el.disabled = true;
    });
  }
  function enablePatientFields() {
    if (!$newPatientForm) return;
    $newPatientForm.querySelectorAll('input, select, textarea').forEach(el => {
      el.disabled = false;
      if (_requiredSnapshot.has(el)) el.required = _requiredSnapshot.get(el);
    });
  }

  function selectPatient(p) {
    state.selectedPatient = p;
    $patientIdInput.value = p.id;
    $patientBadge.textContent = 'Existing';
    $patientBadge.className = 'badge bg-success';
    $spName.textContent = p.full_name;
    $spMeta.textContent = p.patient_code +
      (p.age ? ' · ' + p.age + 'y' : '') +
      (p.gender ? ' · ' + p.gender : '');
    hideLookup();
    $lookupPhone.disabled = true;
    $newPatientForm.style.display = 'none';
    $selectedPatientBox.style.display = 'block';
    disablePatientFields();
    updateBilling();
  }

  if ($btnChangePatient) {
    $btnChangePatient.addEventListener('click', () => {
      state.selectedPatient = null;
      $patientIdInput.value = '';
      $patientBadge.textContent = 'New';
      $patientBadge.className = 'badge bg-secondary';
      $selectedPatientBox.style.display = 'none';
      $lookupPhone.disabled = false;
      $lookupPhone.value = '';
      hideLookup();
      $newPatientForm.style.display = '';
      enablePatientFields();
      updateBilling();
    });
  }

  /* ======================== LABORATORY TYPEAHEAD ======================== */
  let _labJustSelected = false;
  const doLaboratorySearch = debounce(async function () {
    if (!$laboratoryInput || !$laboratoryResults) return;
    if (_labJustSelected) return;
    const q = $laboratoryInput.value.trim();
    if (q.length < 2) {
      $laboratoryResults.style.display = 'none';
      return;
    }
    try {
      const resp = await fetch('/orders/api/laboratory-search?q=' + encodeURIComponent(q));
      const data = await resp.json();
      if (!Array.isArray(data) || data.length === 0) {
        $laboratoryResults.style.display = 'none';
        return;
      }
      $laboratoryResults.innerHTML = '';
      data.forEach(lab => {
        const div = document.createElement('div');
        div.className = 'referral-result';
        div.setAttribute('data-id', lab.id);
        div.textContent = lab.name; /* Removed discount % display */
        div.addEventListener('click', () => {
          $laboratoryInput.value = lab.name;
          console.log('CLICKDEBUG lab=', JSON.stringify(lab)); var _hid = document.getElementById('laboratoryId'); if (_hid) _hid.value = lab.id; console.log('CLICKDEBUG set hidden to:', _hid ? _hid.value : 'null');
          $laboratoryResults.style.display = 'none';

          // Auto-apply discount
          const discPct = document.getElementById('discountPercentInput');
          if (discPct && lab.discount_percent != null) {
            discPct.value = lab.discount_percent;
            discPct.dispatchEvent(new Event('input', { bubbles: true }));
            discPct.dispatchEvent(new Event('change', { bubbles: true }));
          }
        });
        $laboratoryResults.appendChild(div);
      });
      $laboratoryResults.style.display = 'block';
    } catch (err) { console.error('[laboratory-search]', err); }
  }, 200);

    if ($laboratoryInput) {
    $laboratoryInput.addEventListener('input', () => {
        if (!$laboratoryInput.value.trim()) {
            $laboratoryResults.style.display = 'none';
            if ($laboratoryId) $laboratoryId.value = '';
        }
        doLaboratorySearch();
    });
    $laboratoryInput.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        $laboratoryResults.style.display = 'none';
        return;
      }
      const items = Array.from($laboratoryResults.querySelectorAll('.referral-result'));
      if (items.length === 0) return;

      let idx = items.findIndex(i => i.classList.contains('keyboard-active'));

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (idx >= 0) items[idx].classList.remove('keyboard-active');
        idx = (idx + 1) % items.length;
        items[idx].classList.add('keyboard-active');
        items[idx].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (idx >= 0) items[idx].classList.remove('keyboard-active');
        idx = (idx - 1 + items.length) % items.length;
        items[idx].classList.add('keyboard-active');
        items[idx].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        if (idx >= 0) {
          e.preventDefault();
          const item = items[idx];
          const labId = item.getAttribute('data-id');
          const labName = item.textContent.trim();
          _labJustSelected = true;
          $laboratoryInput.value = labName;
          if ($laboratoryId && labId) $laboratoryId.value = labId;
          $laboratoryResults.style.display = 'none';
          $laboratoryResults.innerHTML = '';
          setTimeout(() => { _labJustSelected = false; }, 600);
        }
      }
    });
    // Aggressive close on mousedown
    $laboratoryResults.addEventListener('mousedown', function(e) {
        e.preventDefault();
        e.stopPropagation();
        _labJustSelected = true;
        $laboratoryResults.innerHTML = '';
        $laboratoryResults.style.display = 'none';
        if ($laboratoryInput && $laboratoryId && e.target) {
            // pick the item text (strip icon if any)
            var text = (e.target.textContent || '').trim();
            if (text) {
                $laboratoryInput.value = text;
                // find id
                var match = document.querySelector('#laboratoryResults [data-id="' + text + '"]');
                // fallback: leave id alone
            }
        }
        setTimeout(function() { _labJustSelected = false; }, 600);
    });
    $laboratoryResults.addEventListener('click', function(e) {
        e.preventDefault();
        e.stopPropagation();
        var el = e.target.closest('.referral-result');
        if (el && el.textContent) {
            $laboratoryInput.value = el.textContent.trim();
            var idMatch = el.getAttribute('data-id');
            if (idMatch && $laboratoryId) $laboratoryId.value = idMatch;
        }
        $laboratoryResults.innerHTML = '';
        $laboratoryResults.style.display = 'none';
    });
    document.addEventListener('click', (e) => {
      if (!$laboratoryInput.contains(e.target) && !$laboratoryResults.contains(e.target)) {
        $laboratoryResults.style.display = 'none';
      }
    });
  }

  // Fallback: match lab name to id on every input, regardless of click
  if ($laboratoryInput) {
    $laboratoryInput.addEventListener('blur', function() {
      var name = this.value.trim();
      var hid = document.getElementById('laboratoryId');
      if (!name) { if (hid) hid.value = ''; return; }
      // If already set correctly, don't override
      if (hid && hid.value) return;
      fetch('/orders/api/laboratory-search?q=' + encodeURIComponent(name))
        .then(function(r){ return r.json(); })
        .then(function(data) {
          if (!Array.isArray(data)) return;
          var m = data.find(function(l){ return l.name.toLowerCase() === name.toLowerCase(); });
          if (m && hid) {
            hid.value = m.id;
            // Recompute test prices if any exist
            if (window._labHasRateList && window._labHasRateList()) {
              state.selectedTests.forEach(function(t){
                t.company_rate = _companyRate(t.price, _testPct(t.id));
              });
              renderSelectedTests();
              updateBilling();
            }
          }
        })
        .catch(function(){});
    });
  }

  /* ======================== REFERRAL TYPEAHEAD ======================== */
  let _referralJustSelected = false;
  const doReferralSearch = debounce(async function () {
    if (!$referralInput || !$referralResults) return;
    const q = $referralInput.value.trim();
    if (q.length < 3) {
      $referralResults.style.display = 'none';
      return;
    }
    try {
      const resp = await fetch('/orders/api/referral-search?q=' + encodeURIComponent(q));
      if (!resp.ok) return;
      const data = await resp.json();
      if (!Array.isArray(data) || data.length === 0) {
        $referralResults.style.display = 'none';
        return;
      }
      $referralResults.innerHTML = '';
      data.forEach(r => {
        const div = document.createElement('div');
        div.className = 'referral-result';
        div.setAttribute('data-id', r.id);
        div.innerHTML =
          '<div class="rr-name">' + esc(r.name) + '</div>' +
          (r.clinic ? '<div class="rr-meta">' + esc(r.clinic) + '</div>' : '');
        div.addEventListener('mousedown', (e) => {
          e.preventDefault();
          $referralInput.value = r.name;
          $referralResults.style.display = 'none';
        });
        $referralResults.appendChild(div);
      });
      $referralResults.style.display = 'block';
    } catch (err) { console.error('[referral-search]', err); }
  }, 250);

  if ($referralInput) {
    $referralInput.addEventListener('input', doReferralSearch);
    $referralInput.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && $referralResults) {
        $referralResults.style.display = 'none';
      }
    });
    $referralInput.addEventListener('blur', () => {
      setTimeout(() => {
        if ($referralResults) $referralResults.style.display = 'none';
      }, 150);
    });
  }

  document.addEventListener('click', (e) => {
    if ($referralResults && $referralInput &&
        !$referralResults.contains(e.target) &&
        e.target !== $referralInput) {
      $referralResults.style.display = 'none';
    }
  });

  /* ======================== TEST SEARCH ======================== */
  let currentResults = [];

  const doTestSearch = debounce(async function () {
    const q = $testSearch.value.trim();
    if (q.length < 2) {
      $testSearchResults.style.display = 'none';
      currentResults = [];
      return;
    }
    try {
      const resp = await fetch('/orders/api/test-search?q=' + encodeURIComponent(q));
      const data = await resp.json();
      currentResults = data;
      state.highlightIndex = data.length > 0 ? 0 : -1;
      renderTestResults();
    } catch (err) { console.error('[test-search]', err); }
  }, 250);

  function renderTestResults() {
    if (!currentResults || currentResults.length === 0) {
      $testSearchResults.innerHTML =
        '<div class="test-search-hint">' +
        '<i class="bi bi-search fs-5 d-block mb-1"></i>No tests match</div>';
      $testSearchResults.style.display = 'block';
      return;
    }
    $testSearchResults.innerHTML = '';
    currentResults.forEach((t, idx) => {
      const already = state.selectedTests.some(x => x.id === t.id);
      const div = document.createElement('div');
      div.className = 'test-search-result' +
        (t.is_panel ? ' is-panel' : '') +
        (idx === state.highlightIndex ? ' highlighted' : '');
      if (already) div.style.opacity = '0.5';
      div.innerHTML =
        '<div class="tsr-name">' + esc(t.name) + '</div>' +
        '<div class="tsr-side">' +
        '<span class="tsr-price">' + fmt(t.price) + '</span>' +
        '<i class="bi bi-plus-circle-fill tsr-add ' +
        (already ? 'text-secondary' : 'text-success') + '"></i>' +
        '</div>';
      div.addEventListener('click', () => {
        if (already) return;
        addTest(t);
        $testSearch.value = '';
        $testSearchResults.style.display = 'none';
        currentResults = [];
        $testSearch.focus();
      });
      $testSearchResults.appendChild(div);
    });
    $testSearchResults.style.display = 'block';
  }

  function scrollHighlightIntoView() {
    const hl = $testSearchResults.querySelector('.highlighted');
    if (hl) hl.scrollIntoView({ block: 'nearest' });
  }

  if ($testSearch) {
    $testSearch.addEventListener('input', doTestSearch);
    $testSearch.addEventListener('keydown', (e) => {
      if ($testSearchResults.style.display === 'none' || currentResults.length === 0) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        state.highlightIndex = Math.min(currentResults.length - 1, state.highlightIndex + 1);
        renderTestResults();
        scrollHighlightIntoView();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        state.highlightIndex = Math.max(0, state.highlightIndex - 1);
        renderTestResults();
        scrollHighlightIntoView();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (state.highlightIndex >= 0 && state.highlightIndex < currentResults.length) {
          const t = currentResults[state.highlightIndex];
          const already = state.selectedTests.some(x => x.id === t.id);
          if (!already) {
            addTest(t);
            $testSearch.value = '';
            $testSearchResults.style.display = 'none';
            currentResults = [];
          }
        }
      } else if (e.key === 'Escape') {
        $testSearchResults.style.display = 'none';
      }
    });
  }

  if ($clearTestSearch) {
    $clearTestSearch.addEventListener('click', () => {
      $testSearch.value = '';
      $testSearchResults.style.display = 'none';
      currentResults = [];
      $testSearch.focus();
    });
  }

  document.addEventListener('click', (e) => {
    if ($testSearchResults && !$testSearchResults.contains(e.target) && e.target !== $testSearch) {
      $testSearchResults.style.display = 'none';
    }
  });

  /* ======================== SELECTED TESTS ======================== */
  function _pct() {
    // Current discount percent (0-100)
    const el = document.getElementById('discountPercentInput');
    const v = el ? parseFloat(el.value) || 0 : 0;
    return Math.max(0, Math.min(100, v));
  }

  function _testPct(testId) {
    var labId = (document.getElementById('laboratoryId') || {}).value;
    if (!labId) return 0;
    var map = (window.LAB_RATE_MAP || {})[labId] || {};
    return Number(map[String(testId)] || 0);
  }

  function _labHasRateList() {
    var labId = (document.getElementById('laboratoryId') || {}).value;
    if (!labId) return false;
    var m = (window.LAB_RATE_MAP || {})[labId];
    return !!m && Object.keys(m).length > 0;
  }
  window._labHasRateList = _labHasRateList;

  function _companyRate(price, pct) {
    return Math.round((Number(price) || 0) * (1 - pct / 100) * 100) / 100;
  }

  function addTest(t) {
    if (state.selectedTests.some(x => x.id === t.id)) return;
    const now = new Date();
    const hours = t.turnaround_hours || 24;
    const rpt = new Date(now.getTime() + hours * 3600 * 1000);
    const pct = _pct();
    state.selectedTests.push({
      id: t.id, code: t.code, name: t.name, price: t.price,
      is_panel: t.is_panel,
      parameter_count: t.parameter_count || 0,
      sample_type: t.sample_type || '',
      reporting_date: rpt.toISOString().slice(0, 16),
      company_rate: _companyRate(t.price, _labHasRateList() ? _testPct(t.id) : pct),
      is_outsourced: !!t.is_outsourced,
      max_discount_percent: (t.max_discount_percent != null) ? Number(t.max_discount_percent) : null,
    });
    renderSelectedTests();
    updateBilling();
  }
  window.addTest = addTest;
  window.state = state;
  window.renderSelectedTests = renderSelectedTests;
  window.updateBilling = updateBilling;

  function removeTest(id) {
    state.selectedTests = state.selectedTests.filter(x => x.id !== id);
    renderSelectedTests();
    updateBilling();
  }

  function refreshCompanyRates() {
    const pct = _pct();
    const usingRates = _labHasRateList();
    state.selectedTests.forEach(t => {
      var p = usingRates ? _testPct(t.id) : pct;
      t.company_rate = _companyRate(t.price, p);
    });
    renderSelectedTests();
  }

  function renderSelectedTests() {
    const n = state.selectedTests.length;
    if ($testCountBadge) $testCountBadge.textContent = n + ' selected';
    const body = document.getElementById('basketBody');
    if (!body) return;

    if (n === 0) {
      body.innerHTML = '<tr><td colspan="7" class="selected-empty">' +
        '<i class="bi bi-inbox fs-5 d-block mb-1"></i>' +
        'There is no test in the basket</td></tr>';
      return;
    }

    body.innerHTML = '';
    state.selectedTests.forEach((t, idx) => {
      const tr = document.createElement('tr');
      tr.innerHTML =
        '<td>' +
          '<code>' + esc(t.code) + '</code>' +
          ((t.is_outsourced && t.max_discount_percent != null)
            ? ' <span style="display:inline-block;background:#dc3545;color:#fff;font-size:0.65rem;font-weight:700;padding:1px 6px;border-radius:999px;margin-left:4px;white-space:nowrap;">MAX ' + t.max_discount_percent + '%</span>'
            : '') +
        '</td>' +
        '<td>' + esc(t.name) + '</td>' +
        '<td class="num" style="font-family:Consolas,monospace;">' + esc(t.reporting_date || '') + '</td>' +
        '<td>' + esc(t.sample_type || '—') + '</td>' +
        '<td class="num">' + fmt(t.price) + '</td>' +
        '<td class="num">' + fmt(t.company_rate || 0) + '</td>' +
        '<td class="center">' + (t.locked
          ? '<span class="badge bg-secondary" title="Result already entered — cannot be removed" style="font-size:0.7rem;white-space:nowrap;"><i class="bi bi-lock-fill"></i> Locked</span>'
          : '<button type="button" class="si-remove" data-idx="' + idx + '"><i class="bi bi-x-lg"></i></button>') + '</td>';
      body.appendChild(tr);
    });

    body.querySelectorAll('.si-input').forEach(el => {
      el.addEventListener('input', ev => {
        const i = parseInt(ev.target.getAttribute('data-idx'), 10);
        const f = ev.target.getAttribute('data-field');
        if (state.selectedTests[i]) state.selectedTests[i][f] = ev.target.value;
      });
    });
    // attach children tooltips
    state.selectedTests.forEach((t, idx) => {
      if (!t.is_panel && !t.parameter_count) return;
      var tr = body.querySelectorAll('tr')[idx];
      if (!tr) return;
      __fetchChildren(t.id).then(function(data){
        if (!data || !data.children || !data.children.length) {
          tr.title = '(no children)';
          return;
        }
        var lines = ['Children of ' + data.name + ':'];
        data.children.forEach(function(c){
          lines.push('  ' + c.code + ' — ' + c.name + ' (Rs ' + c.price + ')');
        });
        tr.title = lines.join('\n');
        tr.style.cursor = 'help';
      });
    });

    body.querySelectorAll('.si-remove').forEach(btn => {
      btn.addEventListener('click', ev => {
        const i = parseInt(ev.currentTarget.getAttribute('data-idx'), 10);
        state.selectedTests.splice(i, 1);
        renderSelectedTests();
        updateBilling();
      });
    });
  }

  /* ======================== DISCOUNT — one-way recalculation ======================== */
  // Programmatic .value writes never fire 'input', so there is no feedback loop:
  //   DISCOUNT %  -> recalculateBilling('percent')
  //   DISCOUNT RS -> recalculateBilling('rupees')
  //   AMOUNT RECEIVED -> recalculateBilling('received')
  //   Full button -> recalculateBilling('full')
  //   basket/rate changes -> recalculateBilling('basket')
  if ($discountPercent) {
    $discountPercent.addEventListener('input', () => {
      _discountKind = 'percent';
      recalculateBilling('percent');
      refreshCompanyRates();
    });
  }
  if ($discountAmount) {
    $discountAmount.addEventListener('input', () => {
      _discountKind = 'amount';
      recalculateBilling('rupees');
    });
  }
  if ($paymentAmount) {
    $paymentAmount.addEventListener('input', () => recalculateBilling('received'));
  }
  if ($fillFullAmount) {
    $fillFullAmount.addEventListener('click', () => recalculateBilling('full'));
  }

  /* ======================== BILLING ======================== */
  // Single entry point for ALL billing recalculation.
  // source: 'percent' | 'rupees' | 'received' | 'full' | 'basket'
  // Never dispatches input events, so fields cannot feed back into each other.
  function recalculateBilling(source) {
    const usingRateList = window._labHasRateList && window._labHasRateList();
    const itemPrice = t => usingRateList ? (Number(t.company_rate) || 0) : (Number(t.price) || 0);
    const subtotal = state.selectedTests.reduce((s, t) => s + itemPrice(t), 0);
    const roundedSubtotal = roundMoney(subtotal);
    $sumSubtotal.value = fmt(roundedSubtotal);

    const pctInput = $discountPercent;
    const rsInput = $discountAmount;
    const receivedInput = $paymentAmount;

    // Max discount the basket can possibly carry (every test at its cap)
    const maxAllowed = state.selectedTests.reduce((s, t) => {
      const cap = (t.max_discount_percent != null) ? Number(t.max_discount_percent) : 100;
      return s + itemPrice(t) * cap / 100;
    }, 0);

    let totalDiscount = 0;
    const cappedCodes = [];

    const useAmountMode =
      source === 'rupees' ||
      (_discountKind === 'amount' && source !== 'percent');

    if (useAmountMode) {
      // ---- Rupee mode: absolute discount, clamped to max allowed ----
      const enteredRs = Math.max(0, parseFloat(rsInput?.value) || 0);
      totalDiscount = Math.min(enteredRs, maxAllowed);
      totalDiscount = Math.round(totalDiscount * 100) / 100;
      if (rsInput) rsInput.value = totalDiscount > 0 ? totalDiscount.toFixed(2) : '';
      if (pctInput) {
        pctInput.value = roundedSubtotal > 0
          ? ((totalDiscount / roundedSubtotal) * 100).toFixed(2)
          : '0.00';
      }
    } else {
      // ---- Percent mode: per-test capped percent ----
      const requestedPct = clamp(parseFloat(pctInput?.value) || 0, 0, 100);
      // 'percent' source keeps the user's typed value untouched;
      // other sources just re-derive the same value (no visible change).
      state.selectedTests.forEach(t => {
        const cap = (t.max_discount_percent != null) ? Number(t.max_discount_percent) : null;
        const appliedPct = (cap != null) ? Math.min(requestedPct, cap) : requestedPct;
        totalDiscount += itemPrice(t) * appliedPct / 100;
        if (cap != null && requestedPct > cap) {
          cappedCodes.push(t.code + ' (max ' + cap + '%)');
        }
      });
      totalDiscount = Math.round(totalDiscount * 100) / 100;
      if (totalDiscount > roundedSubtotal) totalDiscount = roundedSubtotal;
      if (rsInput) rsInput.value = totalDiscount > 0 ? totalDiscount.toFixed(2) : '';
    }

    const roundedDiscount = totalDiscount;

    // ---- Non-blocking cap warning banner (percent mode only) ----
    let banner = document.getElementById('capWarningBanner');
    if (cappedCodes.length > 0) {
      if (!banner) {
        banner = document.createElement('div');
        banner.id = 'capWarningBanner';
        banner.className = 'alert alert-warning py-2 px-3 mb-2';
        banner.style.fontSize = '0.85rem';
        const host = document.getElementById('billingForm');
        if (host && host.parentNode) host.parentNode.insertBefore(banner, host);
      }
      const list = cappedCodes.join(', ');
      banner.innerHTML = '<i class="bi bi-exclamation-triangle-fill"></i> Discount capped for: <strong>' + list + '</strong>';
      banner.style.display = '';
    } else if (banner) {
      banner.style.display = 'none';
    }

    // bottom discount line removed — value shown in Discount Rs field
    if ($discountRow) { $discountRow.classList.add('d-none'); $discountRow.style.display = 'none'; }
    if ($sumDiscount) $sumDiscount.value = roundedDiscount > 0 ? ('−' + fmt(roundedDiscount)) : '0';

    // ---- Net total, amount received, balance due ----
    const netTotal = Math.max(0, roundedSubtotal - roundedDiscount);
    $sumTotal.value = fmt(netTotal);
    $sumTotal.dataset.value = netTotal.toFixed(2);

    if (source === 'full' && receivedInput) {
      receivedInput.value = netTotal.toFixed(2);
    }
    const received = Math.max(0, parseFloat(receivedInput?.value) || 0);
    const balance = Math.max(0, netTotal - received);
    $sumBalance.value = fmt(balance);
    $sumBalance.classList.toggle('text-danger', balance > 0.001);
    $sumBalance.classList.toggle('text-success', balance <= 0.001);

    updateSubmitState();
  }

  // Backwards-compatible alias: basket/rate-list changes re-derive billing
  // from whichever discount field the user last edited.
  function updateBilling() { recalculateBilling('basket'); }
  function updateSubmitState() {
    const nameEl = document.getElementById('fld_patient_name');
    const hasPatient = !!state.selectedPatient ||
                       (nameEl && nameEl.value.trim().length > 0);
    const hasTests = state.selectedTests.length > 0;
    if ($submitBtn) $submitBtn.disabled = !(hasPatient && hasTests);
  }

  document.querySelectorAll('#fld_patient_name, #npFullName')
    .forEach(el => el.addEventListener('input', updateSubmitState));

  /* ======================== SUBMIT ======================== */
  if ($orderForm) {
    $orderForm.addEventListener('submit', (e) => {
      // Remove any previously injected hidden fields
      document.querySelectorAll('input[name="test_ids"][type="hidden"]').forEach(el => el.remove());
      document.querySelectorAll('input[name^="reporting_date_"][type="hidden"]').forEach(el => el.remove());
      document.querySelectorAll('input[name^="sample_type_"][type="hidden"]').forEach(el => el.remove());
      document.querySelectorAll('input[name^="company_rate_"][type="hidden"]').forEach(el => el.remove());

      state.selectedTests.forEach(t => {
        // test_ids
        let inp = document.createElement('input');
        inp.type = 'hidden';
        inp.name = 'test_ids';
        inp.value = t.id;
        $orderForm.appendChild(inp);

        // reporting_date
        inp = document.createElement('input');
        inp.type = 'hidden';
        inp.name = 'reporting_date_' + t.id;
        inp.value = t.reporting_date || '';
        $orderForm.appendChild(inp);

        // sample_type
        inp = document.createElement('input');
        inp.type = 'hidden';
        inp.name = 'sample_type_' + t.id;
        inp.value = t.sample_type || '';
        $orderForm.appendChild(inp);

        // company_rate
        inp = document.createElement('input');
        inp.type = 'hidden';
        inp.name = 'company_rate_' + t.id;
        inp.value = t.company_rate != null ? t.company_rate : '';
        $orderForm.appendChild(inp);
      });

      const pctNow = clamp(parseFloat($discountPercent?.value) || 0, 0, 100);
      const amtNow = Math.max(0, parseFloat($discountAmount?.value) || 0);
      const $discountType = document.getElementById('discountType');
      if ($discountType) {
        // 'percent' submits the requested rate (backend re-applies caps);
        // 'amount' submits the clamped rupee total (backend allocates it
        // with the same per-test caps). _discountKind tracks which field
        // the user last typed into.
        if (_discountKind === 'amount' && amtNow > 0) {
          $discountType.value = 'amount';
          if ($discountAmount) $discountAmount.value = amtNow.toFixed(2);
        } else if (pctNow > 0) {
          $discountType.value = 'percent';
        } else {
          $discountType.value = 'amount';
        }
      }

      const printPatient = document.querySelector('input[name="print_patient_copy"]')?.checked || false;
      const printLab = document.querySelector('input[name="print_lab_copy"]')?.checked || false;
      try {
        sessionStorage.setItem('labms_print_patient', printPatient ? '1' : '0');
        sessionStorage.setItem('labms_print_lab', printLab ? '1' : '0');
      } catch (_) {}

      if ($submitBtn) {
        $submitBtn.disabled = true;
        $submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Saving…';
      }
    });
  }

  /* ======================== REVISIT_PREFILL ======================== */
  (function prefillFromRevisit() {
    var data = window.__REVISIT_DATA;
    if (!data || !data.patient) return;

    var p = data.patient;

    var pidInput = document.getElementById('patientIdInput');
    if (pidInput) pidInput.value = p.id;

    function setField(name, value) {
      if (value === undefined || value === null || value === '') return;
      var el = document.querySelector('[name="' + name + '"]');
      if (!el) el = document.getElementById('fld_' + name);
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!value;
      else el.value = value;
    }

    setField('phone', p.phone);
    setField('patient_name', p.name);
    setField('gender', p.gender);
    setField('patient_email', p.email);
    setField('email', p.email);
    setField('patient_address', p.address);
    setField('address', p.address);
    setField('blood_group', p.blood_group);

    var ageVal = document.getElementById('ageValue');
    var ageUnit = document.getElementById('ageUnit');
    var ageHidden = document.getElementById('fld_patient_age');
    if (ageVal && p.age) {
      ageVal.value = p.age;
      if (ageUnit) ageUnit.value = 'years';
      if (ageHidden) ageHidden.value = p.age;
    }

    // ===== REVISIT_DIRECT_FORM =====
    // Skip the pill entirely. Show the form pre-filled and editable.
    var badge = document.getElementById('patientBadge');
    if (badge) {
      badge.textContent = 'Existing';
      badge.className = 'badge bg-success';
    }

    // Fill fields (already done above via setField calls).
    // Phone field: keep it filled but disabled so typeahead doesn't fight.
    // Actually leave it enabled — allow editing.
    var lookupPhone = document.getElementById('lookupPhone');
    if (lookupPhone) {
      lookupPhone.value = p.phone || '';
      lookupPhone.disabled = false;
    }

    // Make sure newPatientForm is visible (form is default)
    var newForm = document.getElementById('newPatientForm');
    if (newForm) newForm.style.display = '';

    // Hide the pill (in case any prior code showed it)
    var selectedBox = document.getElementById('selectedPatientBox');
    if (selectedBox) selectedBox.style.display = 'none';

    // ===== REVISIT_NO_TESTS =====
    // Do NOT pre-select tests on revisit. Reception picks fresh.
  })();

  /* ======================== EDIT MODE PREFILL ======================== */
  function prefillEditMode() {
    var data = window.__EDIT_DATA;
    if (!window.__EDIT_MODE || !data) return;

    var p = data.patient || {};
    var m = data.meta || {};

    function setField(name, value) {
      if (value === undefined || value === null || value === '') return;
      var el = document.querySelector('[name="' + name + '"]');
      if (!el) el = document.getElementById('fld_' + name);
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!value;
      else el.value = value;
    }
    function setId(id, value) {
      if (value === undefined || value === null || value === '') return;
      var el = document.getElementById(id);
      if (el) el.value = value;
    }

    // ---- Patient link + badge ----
    var pidInput = document.getElementById('patientIdInput');
    if (pidInput && p.id) pidInput.value = p.id;
    state.selectedPatient = p.id ? { id: p.id, full_name: p.name } : null;
    var badge = document.getElementById('patientBadge');
    if (badge) {
      badge.textContent = 'Existing';
      badge.className = 'badge bg-success';
    }
    var newForm = document.getElementById('newPatientForm');
    if (newForm) newForm.style.display = '';
    var selectedBox = document.getElementById('selectedPatientBox');
    if (selectedBox) selectedBox.style.display = 'none';

    // ---- Patient fields (order snapshot values) ----
    setField('patient_name', p.name);
    setField('patient_phone', p.phone);
    setField('phone', p.phone);
    setField('patient_email', p.email);
    setField('email', p.email);
    setField('patient_address', p.address);
    setField('address', p.address);
    setField('gender', p.gender);
    setField('patient_gender', p.gender);
    setField('blood_group', p.blood_group);
    setField('patient_blood_group', p.blood_group);
    setField('marital_status', p.marital_status);
    setField('mrn', p.mrn);
    setField('patient_mr_no', p.mrn);
    setField('patient_cnic', p.cnic);
    setField('patient_father_husband', p.father_husband);
    setField('date_of_birth', p.dob);

    if ($ageValue && p.age_value != null) {
      $ageValue.value = p.age_value;
      if ($ageUnit && p.age_unit) $ageUnit.value = p.age_unit;
      $ageValue.dispatchEvent(new Event('input', { bubbles: true }));
      $ageUnit.dispatchEvent(new Event('change', { bubbles: true }));
    } else if ($ageValue && p.age) {
      $ageValue.value = p.age;
      if ($ageUnit) $ageUnit.value = 'years';
      $ageValue.dispatchEvent(new Event('input', { bubbles: true }));
    }

    // ---- Order metadata ----
    setField('company_name', m.company_name);
    setField('laboratoryInput', m.company_name);
    setId('laboratoryId', m.company_id);
    setField('referred_by', m.referred_by);
    setField('referralInput', m.referred_by);
    setField('notes', m.notes);
    setField('urgent', m.urgent ? 1 : '');

    // Registration Date is readonly and server-rendered from `now`
    // (route passes the order's sample_collected_at) — nothing to set.

    // ---- Billing ----
    setId('discountPercentInput', m.discount_percent);
    setId('discountAmountInput', m.discount_amount);
    setField('discount_reason', m.discount_reason);
    setId('discountType', m.discount_type);
    _discountKind = (m.discount_type === 'amount') ? 'amount' : 'percent';
    setId('paymentAmount', m.paid_amount);
    setId('paymentMethod', m.payment_method);
    setId('paymentReference', m.payment_reference);

    // ---- Basket: existing tests (locked rows keep their lock badge) ----
    (data.tests || []).forEach(function (t) {
      state.selectedTests.push({
        id: t.id,
        code: t.code,
        name: t.name,
        price: Number(t.price) || 0,
        is_panel: !!t.is_panel,
        parameter_count: t.parameter_count || 0,
        sample_type: t.sample_type || '',
        reporting_date: t.reporting_date || '',
        company_rate: t.company_rate !== '' && t.company_rate != null ? Number(t.company_rate) : null,
        is_outsourced: !!t.is_outsourced,
        max_discount_percent: (t.max_discount_percent != null) ? Number(t.max_discount_percent) : null,
        locked: !!t.locked,
        order_item_id: t.order_item_id,
      });
    });

    renderSelectedTests();
    updateBilling();
    updateSubmitState();
  }

  /* ======================== INIT ======================== */
  prefillEditMode();
  updateBilling();

  setTimeout(function () {
    if ($lookupPhone && !$lookupPhone.disabled) {
      $lookupPhone.focus();
    } else if (document.getElementById('fld_patient_name')) {
      document.getElementById('fld_patient_name').focus();
    } else if ($testSearch) {
      $testSearch.focus();
    }
  }, 100);


})();

/* ======================== PATIENT HISTORY MODAL ======================== */
window.addEventListener('DOMContentLoaded', function () {
  function _esc(s) {
    if (s == null) return '';
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function _dbnc(fn, delay) {
    let t;
    return function (...args) {
      clearTimeout(t);
      t = setTimeout(() => fn.apply(this, args), delay);
    };
  }

  const $modal = document.getElementById('patientHistoryModal');
  const $search = document.getElementById('historySearch');
  const $results = document.getElementById('historyResults');
  const $skipBtn = document.getElementById('skipHistoryBtn');

  if (!$modal) return;

  const params = new URLSearchParams(window.location.search);
  if (!params.get('patient_id') && !params.get('revisit_from') && !window.__EDIT_MODE) {
    const m = new bootstrap.Modal($modal, { backdrop: 'static', keyboard: false });
    m.show();
    // Focus search input after the modal finishes showing
    $modal.addEventListener('shown.bs.modal', function () {
      setTimeout(function () { if ($search) $search.focus(); }, 30);
    }, { once: true });
  }

  const doSearch = _dbnc(async function () {
    const q = ($search.value || '').trim();
    if (q.length < 2) { $results.innerHTML = ''; return; }
    try {
      const resp = await fetch('/orders/api/patient-lookup?q=' + encodeURIComponent(q));
      const data = await resp.json();
      renderHistoryResults(data || []);
    } catch (err) { console.error('[history-search]', err); }
  }, 250);

  function renderHistoryResults(list) {
    if (!list.length) {
      $results.innerHTML = '<div class="text-muted small">No matches. Click New Patient to continue.</div>';
      return;
    }
    $results.innerHTML = '';
    list.forEach(p => {
      const row = document.createElement('div');
      row.className = 'border rounded p-2 mb-2 d-flex justify-content-between align-items-center';
      row.innerHTML =
        '<div>' +
        '<div class="fw-bold">' + _esc(p.full_name) + '</div>' +
        '<div class="small text-muted">' + _esc(p.patient_code) + ' · ' + _esc(p.phone || '') + ' · ' + _esc(p.age || '') + ' / ' + _esc(p.gender || '') + '</div>' +
        (p.last_visit ? '<div class="small"><i class="bi bi-clock-history"></i> Last visit: <b>' + _esc(p.last_visit) + '</b> · ' + _esc(String(p.order_count)) + ' order(s)</div>' : '') +
        '</div>' +
        '<button type="button" class="btn btn-sm btn-primary">Use</button>';
      row.querySelector('button').addEventListener('click', () => fillPatient(p));
      $results.appendChild(row);
    });
  }

  function fillPatient(p) {
    const $pid = document.getElementById('patientIdInput');
    if ($pid) $pid.value = p.id;

    const setVal = (sel, v) => { const el = document.querySelector(sel); if (el) el.value = v || ''; };
    setVal('input[name="phone"]', p.phone);
    setVal('input[name="patient_phone"]', p.phone);
    setVal('input[name="patient_name"]', p.full_name);
    setVal('input[name="patient_email"]', p.email);
    setVal('input[name="patient_address"]', p.address);
    setVal('select[name="gender"]', p.gender);
    setVal('select[name="blood_group"]', p.blood_group);

    const ageEl = document.getElementById('ageValue');
    if (ageEl && p.age) ageEl.value = p.age;
    const unitEl = document.getElementById('ageUnit');
    if (unitEl) unitEl.value = 'years';

    const box = document.getElementById('selectedPatientBox');
    const nameEl = document.getElementById('spName');
    const metaEl = document.getElementById('spMeta');
    if (box && nameEl && metaEl) {
      nameEl.textContent = p.full_name;
      metaEl.textContent = ' · ' + p.patient_code + ' · ' + (p.phone || '');
      box.style.display = 'block';
      // Form stays visible and editable — do NOT hide it
    }

    // Change patient button — reveal form again
    const $change = document.getElementById('btnChangePatient');
    if ($change && !$change.dataset._wired) {
      $change.dataset._wired = '1';
      $change.addEventListener('click', () => {
        if (box) box.style.display = 'none';
        const inst2 = bootstrap.Modal.getOrCreateInstance($modal);
        inst2.show();
      });
    }

    const inst = bootstrap.Modal.getInstance($modal);
    if (inst) inst.hide();
  }

  let _hlIdx = -1;
  function _highlightResult(delta) {
    const rows = $results.querySelectorAll('.border.rounded');
    if (!rows.length) return;
    _hlIdx = Math.max(0, Math.min(rows.length - 1, _hlIdx + delta));
    rows.forEach((r, i) => {
      r.style.background = (i === _hlIdx) ? '#e7f1ff' : '';
      r.style.borderColor = (i === _hlIdx) ? '#0d6efd' : '';
    });
    rows[_hlIdx].scrollIntoView({ block: 'nearest' });
  }
  function _pickHighlighted() {
    const rows = $results.querySelectorAll('.border.rounded');
    if (_hlIdx >= 0 && rows[_hlIdx]) {
      const btn = rows[_hlIdx].querySelector('button');
      if (btn) btn.click();
    }
  }
  $search.addEventListener('input', function () { _hlIdx = -1; doSearch(); });
  $search.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { e.preventDefault(); _highlightResult(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); _highlightResult(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); _pickHighlighted(); }
    else if (e.key === 'Escape') {
      const inst = bootstrap.Modal.getInstance($modal);
      if (inst) inst.hide();
    }
  });
  $skipBtn.addEventListener('click', () => {
    const inst = bootstrap.Modal.getInstance($modal);
    if (inst) inst.hide();
  });
});

/* ======================== TYPEAHEAD KEYBOARD NAV ======================== */
document.addEventListener('DOMContentLoaded', function () {
  function wireKeys(inputId, resultsId) {
    const input = document.getElementById(inputId);
    const results = document.getElementById(resultsId);
    if (!input || !results) return;

    let idx = -1;

    function items() {
      return results.querySelectorAll('.referral-result');
    }

    function highlight(delta) {
      const list = items();
      if (!list.length) return;
      idx = Math.max(0, Math.min(list.length - 1, idx + delta));
      list.forEach((el, i) => {
        el.style.background = (i === idx) ? '#e7f1ff' : '';
        el.style.fontWeight = (i === idx) ? '700' : '';
      });
      list[idx].scrollIntoView({ block: 'nearest' });
    }

    function pick() {
      const list = items();
      if (idx >= 0 && list[idx]) list[idx].click();
    }

    input.addEventListener('keydown', function (e) {
      if (input.disabled) return;
      const list = items();
      if (e.key === 'ArrowDown') { e.preventDefault(); highlight(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(-1); }
      else if (e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        var target = (idx >= 0 && list[idx]) ? list[idx] : (list.length > 0 ? list[0] : null);
        if (target) {
          // Extract visible name — prefer .rr-name, fall back to textContent
          var nameNode = target.querySelector('.rr-name') || target;
          var picked = (nameNode.textContent || '').trim();
          // Also grab the hidden id if present
          var idAttr = target.dataset.id || (target.querySelector('[data-id]') || {}).dataset?.id;
          // Set value and fire events
          input.value = picked;
          if (idAttr) {
            var $idField = document.getElementById(inputId.replace('Input', 'Id'));
            if ($idField) $idField.value = idAttr;
          }
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          results.style.display = 'none';
          idx = -1;
        }
      }
      else if (e.key === 'Escape') { results.style.display = 'none'; idx = -1; }
    });

    input.addEventListener('input', function () { idx = -1; });
  }

  wireKeys('laboratoryInput', 'laboratoryResults');
  wireKeys('referralInput', 'referralResults');
  wireKeys('historySearch', 'historyResults');
});
