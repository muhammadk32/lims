/* ==========================================================
   Curtain Login — entrance reveal, particles, submit flow
   ========================================================== */
(function () {
  'use strict';

  var veilLeft = document.querySelector('.login-veil-left');
  var veilRight = document.querySelector('.login-veil-right');
  var curtain = document.getElementById('loginCurtain');
  var card = document.getElementById('loginCard');
  var form = document.getElementById('loginForm');
  var submitBtn = document.getElementById('loginBtn');
  var particlesBox = document.getElementById('curtainParticles');
  var isMobile = window.matchMedia('(max-width: 767.98px)').matches;

  /* ---------- 1. Entrance: part the curtains open ---------- */
  function openVeils() {
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (veilLeft) veilLeft.classList.add('open-left');
        if (veilRight) veilRight.classList.add('open-right');
      });
    });
    // Remove veils from the DOM once the transition finishes
    setTimeout(function () {
      if (veilLeft) veilLeft.remove();
      if (veilRight) veilRight.remove();
    }, 1400);
  }

  /* ---------- 2. Floating particles inside the curtain ---------- */
  function spawnParticles() {
    if (!particlesBox) return;
    var count = isMobile ? 14 : 22;
    for (var i = 0; i < count; i++) {
      var p = document.createElement('span');
      var roll = Math.random();
      var kind = roll < 0.22 ? 'mol' : roll < 0.4 ? 'cross' : roll < 0.55 ? 'ring' : 'orb';
      var size = kind === 'cross' ? 8 + Math.random() * 8
               : kind === 'ring'  ? 10 + Math.random() * 12
               : 3 + Math.random() * 7;
      p.className = 'curtain-particle ' + kind;
      p.style.width = size + 'px';
      p.style.height = size + 'px';
      p.style.left = (Math.random() * 100) + '%';
      p.style.top = (Math.random() * 100) + '%';
      p.style.setProperty('--dx', (Math.random() * 80 - 40) + 'px');
      p.style.setProperty('--dy', (Math.random() * 80 - 40) + 'px');
      p.style.setProperty('--dur', (10 + Math.random() * 14) + 's');
      p.style.setProperty('--delay', (-Math.random() * 12) + 's');
      p.style.setProperty('--op', (0.25 + Math.random() * 0.5).toFixed(2));
      particlesBox.appendChild(p);
    }
  }

  /* ---------- 3. Submit: curtain slides over form, then posts ---------- */
  var submitting = false;

  function handleSubmit(e) {
    if (submitting) {
      e.preventDefault();
      return;
    }
    submitting = true;
    e.preventDefault();

    card.classList.add('is-submitting');
    curtain.classList.add('covering');

    if (isMobile) {
      // On mobile the curtain must slide down from above
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          curtain.classList.add('slide-down');
        });
      });
    }

    // Native submit after the curtain animation has had time to cover
    setTimeout(function () {
      form.submit(); // bypasses this handler; posts to /login unchanged
    }, isMobile ? 1100 : 950);
  }

  if (form) form.addEventListener('submit', handleSubmit);
  if (submitBtn) {
    submitBtn.addEventListener('click', function () {
      if (!submitBtn.form.checkValidity()) {
        submitBtn.form.reportValidity();
      }
    });
  }

  /* ---------- 4. Subtle 3D tilt of the card following the mouse ---------- */
  function initTilt() {
    if (isMobile || !card || !window.matchMedia('(pointer: fine)').matches) return;
    var maxTilt = 5; // degrees
    card.addEventListener('mousemove', function (e) {
      var r = card.getBoundingClientRect();
      var px = (e.clientX - r.left) / r.width - 0.5;
      var py = (e.clientY - r.top) / r.height - 0.5;
      card.classList.add('tilted');
      card.style.transform =
        'perspective(1100px) rotateY(' + (px * maxTilt) + 'deg)' +
        ' rotateX(' + (-py * maxTilt) + 'deg)';
    });
    card.addEventListener('mouseleave', function () {
      card.classList.remove('tilted');
      card.style.transform = '';
    });
  }

  /* ---------- init ---------- */
  spawnParticles();
  initTilt();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', openVeils);
  } else {
    openVeils();
  }
})();
