/* Guard check-in: typeahead search + form fill. Vanilla JS, zero dependencies. */
(function () {
  const input = document.getElementById("search-input");
  const results = document.getElementById("search-results");
  if (!input || !results) return;

  const fields = {
    unit: document.getElementById("f-unit-id"),
    guest: document.getElementById("f-guest-id"),
    name: document.getElementById("f-visitor-name"),
    plate: document.getElementById("f-visitor-plate"),
    override: document.getElementById("f-override"),
    hint: document.getElementById("selection-hint"),
  };

  let timer = null;
  input.addEventListener("input", function () {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) {
      results.style.display = "none";
      return;
    }
    timer = setTimeout(function () {
      fetch("/api/search?q=" + encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (data) { renderResults(data.results); })
        .catch(function () { results.style.display = "none"; });
    }, 140);
  });

  document.addEventListener("click", function (e) {
    if (!results.contains(e.target) && e.target !== input) results.style.display = "none";
  });

  function renderResults(items) {
    if (!items.length) {
      results.innerHTML = '<div class="hit"><span class="sub">No matches — enter the visitor manually below</span></div>';
      results.style.display = "block";
      return;
    }
    results.innerHTML = "";
    items.forEach(function (item) {
      const div = document.createElement("div");
      div.className = "hit";
      const left = document.createElement("span");
      left.textContent = item.label;
      const right = document.createElement("span");
      right.className = "sub";
      right.textContent = item.sublabel;
      div.appendChild(left);
      div.appendChild(right);
      div.addEventListener("click", function () { pick(item); });
      results.appendChild(div);
    });
    results.style.display = "block";
  }

  function pick(item) {
    results.style.display = "none";
    input.value = "";
    fields.unit.value = item.unit_id || "";
    fields.guest.value = item.guest_id || "";
    if (item.visitor_name) fields.name.value = item.visitor_name;
    if (item.plate) fields.plate.value = item.plate;
    let hint = item.label + " — " + item.sublabel;
    if (item.type === "guest" && item.authorized) hint += " ✓ pre-authorized";
    if (item.type === "guest" && !item.authorized) hint += " — NOT currently authorized, override required";
    if (item.unit_info) {
      const info = item.unit_info;
      if (info.secret_word) hint += "\nSecret word: " + info.secret_word;
      if (info.health_info) hint += "\nHealth info: " + info.health_info;
      if (info.emergency_contact) hint += "\nEmergency contact: " + info.emergency_contact;
      if (info.directions) hint += "\nDirections: " + info.directions;
    }
    fields.hint.textContent = hint;
    fields.hint.style.whiteSpace = "pre-line";
    fields.hint.className = item.authorized === false ? "flash flash-error" : "flash flash-info";
    if (item.authorized === false && fields.override) fields.override.checked = false;
    fields.name.focus();
  }
})();

/* Scan page: keep focus in the code input for keyboard-wedge scanners. */
(function () {
  const scan = document.getElementById("scan-input");
  if (!scan) return;
  scan.focus();
  scan.addEventListener("blur", function () {
    setTimeout(function () { scan.focus(); }, 50);
  });
})();
