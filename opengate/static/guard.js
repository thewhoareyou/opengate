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
    email: document.getElementById("f-visitor-email"),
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
    if (item.visitor_email && fields.email) fields.email.value = item.visitor_email;
    let hint = item.label + " — " + item.sublabel;
    if (item.denied) hint += "\n⛔ THIS VISITOR IS ON THE DENIED LIST";
    else if (item.type === "guest" && item.authorized) hint += " ✓ pre-authorized";
    else if (item.type === "guest" && !item.authorized) hint += " — NOT currently authorized, override required";
    if (item.one_time) hint += "\nOne-time pass — will be consumed by this admission";
    if (item.unit_info) {
      const info = item.unit_info;
      if (info.secret_word) hint += "\nSecret word: " + info.secret_word;
      if (info.health_info) hint += "\nHealth info: " + info.health_info;
      if (info.emergency_contact) hint += "\nEmergency contact: " + info.emergency_contact;
      if (info.pets) hint += "\nPets: " + info.pets;
      if (info.resident_note) hint += "\nNote from resident: " + info.resident_note;
      if (info.directions) hint += "\nDirections: " + info.directions;
      if (info.call_in_pins && info.call_in_pins.length) hint += "\nCall-in PIN: " + info.call_in_pins.join(", ");
    }
    // resident photo, when on file, renders above the text hints for visual verification
    if (item.photo_url) {
      hint = hint ? hint : "";
      const img = document.createElement("img");
      img.src = item.photo_url;
      img.alt = "resident photo";
      img.style.cssText = "max-width:110px;border-radius:8px;display:block;margin-bottom:0.5rem;";
      fields.hint.replaceChildren(img);
      fields.hint.appendChild(document.createTextNode(hint));
    } else {
      fields.hint.textContent = hint;
    }
    fields.hint.style.whiteSpace = "pre-line";
    fields.hint.className = (item.authorized === false || item.denied) ? "flash flash-error" : "flash flash-info";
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
